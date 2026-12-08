import React, { useCallback, useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useRouter, type Href } from "expo-router";

import { ApiError } from "@/api/client";
import {
  ALERT_EVENT_TYPE_META,
  ALERT_SEVERITY_META,
  buildAlertItemHref,
  useAlertNotificationsQuery,
  useMarkAllNotificationsReadMutation,
  useMarkNotificationReadMutation,
  type AlertNotificationItem,
} from "@/api/queries/alerts";
import { sanitizeClientError } from "@/api/sanitizer";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  BellIcon,
  Button,
  ChevronRightIcon,
  EmptyState,
  ErrorRetry,
  SegmentedTabs,
  SkeletonShimmer,
  useToast,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatDateVi } from "@/utils/format-vn";
import { triggerErrorHaptic, triggerPrimaryActionHaptic } from "@/utils/haptics";
import { useAlertForensicLauncher } from "@/screens/forensic/alert-forensic-action";

type InboxFilter = "all" | "unread";

export interface AlertsInboxTabProps {
  readonly enabled: boolean;
}

export function AlertsInboxTab({ enabled }: AlertsInboxTabProps): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const [filter, setFilter] = useState<InboxFilter>("all");
  const forensic = useAlertForensicLauncher(enabled);

  const notificationsQuery = useAlertNotificationsQuery({
    unreadOnly: filter === "unread",
    limit: 50,
    offset: 0,
    enabled,
  });
  const markReadMutation = useMarkNotificationReadMutation();
  const markAllMutation = useMarkAllNotificationsReadMutation();

  const items = notificationsQuery.data?.items ?? [];
  const unreadCount = notificationsQuery.data?.unread_count ?? 0;

  const filterOptions = useMemo<readonly TabOption<InboxFilter>[]>(
    () => [
      { key: "all", label: "Tất cả", testID: "s17-filter-all" },
      { key: "unread", label: `Chưa đọc (${unreadCount})`, testID: "s17-filter-unread" },
    ],
    [unreadCount],
  );

  const handleMarkSingleRead = useCallback(
    async (notificationId: string) => {
      if (markReadMutation.isPending) return;
      try {
        await markReadMutation.mutateAsync(notificationId);
        void triggerPrimaryActionHaptic();
      } catch (err) {
        void triggerErrorHaptic();
        const msg =
          err instanceof ApiError
            ? err.message
            : sanitizeClientError(err instanceof Error ? err.message : "", 0);
        showToast(msg, "error");
      }
    },
    [markReadMutation, showToast],
  );

  const handleMarkAllRead = useCallback(async () => {
    if (markAllMutation.isPending || unreadCount === 0) return;
    try {
      const res = await markAllMutation.mutateAsync();
      void triggerPrimaryActionHaptic();
      showToast(
        res.updated_count > 0
          ? `Đã đánh dấu đã đọc ${res.updated_count} thông báo.`
          : "Tất cả thông báo đã được đọc.",
        "success",
      );
    } catch (err) {
      void triggerErrorHaptic();
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      showToast(msg, "error");
    }
  }, [markAllMutation, showToast, unreadCount]);

  const handleOpenNotification = useCallback(
    (item: AlertNotificationItem) => {
      if (!item.is_read) {
        void markReadMutation.mutateAsync(item.notification_id).catch(() => undefined);
      }
      const targetHref = buildAlertItemHref(item);
      router.push(targetHref as Href);
    },
    [markReadMutation, router],
  );

  return (
    <View testID="s17-inbox-panel" style={{ gap: spacing[3] }}>
      <View
        style={[
          styles.summaryCard,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing[3],
            gap: spacing["2_5"],
          },
        ]}
      >
        <View style={styles.summaryTopRow}>
          <View style={styles.flexOne}>
            <Text
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.sectionTitle.fontSize,
                lineHeight: typography.scale.sectionTitle.lineHeight,
                fontWeight: "700",
              }}
            >
              Hộp thư cảnh báo
            </Text>
            <Text
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: unreadCount > 0 ? colors.risk.high : colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                },
              ]}
            >
              {unreadCount > 0
                ? `${unreadCount} cảnh báo chưa đọc`
                : "Không có cảnh báo chưa đọc"}
            </Text>
          </View>

          <Button
            testID="s17-mark-all-read-btn"
            title="Đọc tất cả"
            variant="secondary"
            size="sm"
            disabled={unreadCount === 0}
            loading={markAllMutation.isPending}
            onPress={() => {
              void handleMarkAllRead();
            }}
          />
        </View>

        <SegmentedTabs
          testID="s17-inbox-filter"
          options={filterOptions}
          value={filter}
          onChange={setFilter}
        />
      </View>

      {notificationsQuery.isLoading && !notificationsQuery.data ? (
        <View testID="s17-inbox-loading" style={{ gap: spacing[2] }}>
          <SkeletonShimmer height={96} />
          <SkeletonShimmer height={96} />
        </View>
      ) : notificationsQuery.error && !notificationsQuery.data ? (
        <ErrorRetry
          testID="s17-inbox-error"
          message={sanitizeClientError(notificationsQuery.error.message, 0)}
          onRetry={() => {
            void notificationsQuery.refetch();
          }}
        />
      ) : items.length === 0 ? (
        <EmptyState
          testID="s17-inbox-empty"
          icon={<BellIcon size={22} color={colors.ink.muted} />}
          title={
            filter === "unread"
              ? "Không có thông báo chưa đọc"
              : "Chưa có cảnh báo phát sinh"
          }
          description="Khi doanh nghiệp trong danh sách theo dõi kích hoạt sự kiện BCTC, nhóm cảnh báo rủi ro hoặc ngưỡng Merton DTD, thông báo sẽ xuất hiện tại đây."
        />
      ) : (
        <View style={{ gap: spacing[2] }}>
          {items.map((item) => {
            const sevMeta = ALERT_SEVERITY_META[item.severity] ?? ALERT_SEVERITY_META.INFO;
            const eventMeta = ALERT_EVENT_TYPE_META[item.event_type];
            const sevBg =
              sevMeta.tone === "high"
                ? colors.risk.highSoft
                : sevMeta.tone === "mid"
                  ? colors.risk.midSoft
                  : colors.brand.accentSoft;
            const sevFg =
              sevMeta.tone === "high"
                ? colors.risk.high
                : sevMeta.tone === "mid"
                  ? colors.risk.mid
                  : colors.brand.accentInk;

            return (
              <View
                key={item.notification_id}
                style={[
                  styles.notifCard,
                  {
                    backgroundColor: colors.surface.surface,
                    borderColor: item.is_read
                      ? colors.border.default
                      : colors.brand.accentInk,
                    borderRadius: radius.lg,
                    overflow: "hidden",
                  },
                ]}
              >
                <Pressable
                  testID={`s17-notif-card-${item.notification_id}`}
                  onPress={() => handleOpenNotification(item)}
                  accessibilityRole="button"
                  accessibilityLabel={`Mở chi tiết cảnh báo ${item.ticker}: ${sanitizeTextVi(item.title_vi)}`}
                  style={({ pressed }) => [
                    styles.notifBodyPress,
                    {
                      padding: spacing[3],
                      gap: spacing["1_5"],
                      backgroundColor: pressed
                        ? colors.surface.surfaceHover
                        : colors.surface.surface,
                    },
                  ]}
                >
                  <View style={styles.notifHeaderRow}>
                    <View style={[styles.badgeCluster, { gap: spacing["1_5"] }]}>
                      {!item.is_read ? (
                        <View
                          style={[
                            styles.unreadDot,
                            {
                              backgroundColor: colors.risk.high,
                              borderRadius: radius.sm,
                            },
                          ]}
                        />
                      ) : null}
                      <View
                        style={[
                          styles.pillBadge,
                          {
                            backgroundColor: colors.surface.surfaceMuted,
                            borderRadius: radius.sm,
                            paddingHorizontal: spacing[2],
                            paddingVertical: 2,
                          },
                        ]}
                      >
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
                          {item.ticker}
                        </Text>
                      </View>
                      <View
                        style={[
                          styles.pillBadge,
                          {
                            backgroundColor: sevBg,
                            borderRadius: radius.sm,
                            paddingHorizontal: spacing[2],
                            paddingVertical: 2,
                          },
                        ]}
                      >
                        <Text
                          style={{
                            color: sevFg,
                            fontFamily: typography.fontFamily.sansPrimary,
                            fontSize: typography.scale.caption.fontSize,
                            fontWeight: "700",
                          }}
                        >
                          {sevMeta.labelVi}
                        </Text>
                      </View>
                    </View>

                    <View style={[styles.dateCluster, { gap: spacing[1] }]}>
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
                        {formatDateVi(item.created_at)}
                      </Text>
                      <ChevronRightIcon size={16} color={colors.ink.subtle} />
                    </View>
                  </View>

                  <Text
                    selectable
                    style={{
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.body.fontSize,
                      lineHeight: typography.scale.body.lineHeight,
                      fontWeight: item.is_read ? "500" : "700",
                    }}
                  >
                    {sanitizeTextVi(item.title_vi, "Cảnh báo định lượng mới")}
                  </Text>

                  <Text
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      lineHeight: typography.scale.caption.lineHeight,
                    }}
                  >
                    {eventMeta?.labelVi ?? item.event_type}
                  </Text>
                </Pressable>

                {forensic.renderCardAction(item)}

                {!item.is_read ? (
                  <View
                    style={[
                      styles.notifActionBar,
                      {
                        borderTopColor: colors.border.default,
                        backgroundColor: colors.surface.surfaceMuted,
                        paddingHorizontal: spacing[3],
                        paddingVertical: spacing[1],
                      },
                    ]}
                  >
                    <Pressable
                      testID={`s17-mark-read-${item.notification_id}`}
                      disabled={markReadMutation.isPending}
                      onPress={() => {
                        void handleMarkSingleRead(item.notification_id);
                      }}
                      accessibilityRole="button"
                      accessibilityLabel={`Đánh dấu đã đọc cảnh báo ${item.ticker}`}
                      style={({ pressed }) => [
                        styles.markReadBtn,
                        {
                          borderRadius: radius.sm,
                          paddingHorizontal: spacing[2],
                          backgroundColor: pressed
                            ? colors.surface.surfaceHover
                            : "transparent",
                        },
                      ]}
                    >
                      <Text
                        style={{
                          color: colors.brand.accentInk,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.caption.fontSize,
                          fontWeight: "600",
                        }}
                      >
                        Đánh dấu đã đọc
                      </Text>
                    </Pressable>
                  </View>
                ) : null}
              </View>
            );
          })}
        </View>
      )}
      {forensic.sheetElement}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
    minWidth: 0,
  },
  summaryCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  summaryTopRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  notifCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  notifBodyPress: {
    width: "100%",
  },
  notifHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  badgeCluster: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
    flexShrink: 1,
  },
  unreadDot: {
    width: 8,
    height: 8,
  },
  pillBadge: {
    borderCurve: "continuous",
  },
  dateCluster: {
    flexDirection: "row",
    alignItems: "center",
    flexShrink: 0,
  },
  notifActionBar: {
    borderTopWidth: 1,
    flexDirection: "row",
    justifyContent: "flex-end",
  },
  markReadBtn: {
    minHeight: 44,
    justifyContent: "center",
  },
});
