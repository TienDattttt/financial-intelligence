import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";
import { useQueryClient } from "@tanstack/react-query";

import {
  ALERTS_DEVICES_QUERY_KEY,
  ALERTS_NOTIFICATIONS_QUERY_KEY,
  ALERTS_SUBSCRIPTION_QUERY_KEY,
  AUTH_ME_QUERY_KEY,
  useAlertNotificationsQuery,
} from "@/api/queries/alerts";
import { useSession } from "@/auth/session-provider";
import {
  BellIcon,
  Button,
  ContinuityTopBar,
  EmptyState,
  LegalFooter,
  SegmentedTabs,
  SkeletonShimmer,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { AlertsChannelsTab } from "./channels-tab";
import { AlertsInboxTab } from "./inbox-tab";

export type AlertsScreenTab = "inbox" | "channels";

export function parseAlertsScreenTab(raw: string | null | undefined): AlertsScreenTab {
  if (typeof raw === "string" && raw.trim().toLowerCase() === "channels") {
    return "channels";
  }
  return "inbox";
}

export interface AlertsScreenProps {
  readonly initialTab?: string | null;
}

export function AlertsScreen({ initialTab }: AlertsScreenProps): React.ReactElement {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { width } = useWindowDimensions();
  const { colors, platform, spacing, typography } = useTheme();
  const session = useSession();

  const parsedInitialTab = useMemo(() => parseAlertsScreenTab(initialTab), [initialTab]);
  const [activeTab, setActiveTab] = useState<AlertsScreenTab>(parsedInitialTab);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshEpoch, setRefreshEpoch] = useState(0);

  useEffect(() => {
    setActiveTab(parsedInitialTab);
  }, [parsedInitialTab]);

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const isAuthenticated = session.status === "authenticated";
  const notificationsSummaryQuery = useAlertNotificationsQuery({
    unreadOnly: false,
    limit: 50,
    offset: 0,
    enabled: isAuthenticated,
  });

  const unreadCount = isAuthenticated
    ? notificationsSummaryQuery.data?.unread_count ?? 0
    : 0;

  const tabOptions = useMemo<readonly TabOption<AlertsScreenTab>[]>(
    () => [
      {
        key: "inbox",
        label: "Hộp thư",
        badge: unreadCount > 0 ? unreadCount : undefined,
        testID: "s17-tab-inbox",
      },
      {
        key: "channels",
        label: "Kênh & Quy tắc",
        testID: "s18-tab-channels",
      },
    ],
    [unreadCount],
  );

  const handleRefresh = useCallback(async () => {
    if (!isAuthenticated) return;
    setRefreshing(true);
    try {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ALERTS_NOTIFICATIONS_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: ALERTS_SUBSCRIPTION_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: ALERTS_DEVICES_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: AUTH_ME_QUERY_KEY }),
      ]);
      setRefreshEpoch((prev) => prev + 1);
    } finally {
      setRefreshing(false);
    }
  }, [isAuthenticated, queryClient]);

  return (
    <View style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar
        variant="push"
        title="Trung tâm Cảnh báo"
        unreadAlertsCount={unreadCount}
        showAlerts={false}
      />

      <ScrollView
        style={styles.flexOne}
        keyboardShouldPersistTaps="handled"
        contentInsetAdjustmentBehavior="automatic"
        refreshControl={
          isAuthenticated ? (
            <RefreshControl
              refreshing={refreshing}
              onRefresh={() => {
                void handleRefresh();
              }}
              tintColor={colors.brand.accentInk}
            />
          ) : undefined
        }
        contentContainerStyle={{
          paddingHorizontal: gutter,
          paddingTop: spacing[3],
          paddingBottom: spacing[8],
          gap: spacing[3],
        }}
      >
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.screenTitle.fontSize,
            lineHeight: typography.scale.screenTitle.lineHeight,
            fontWeight: "700",
          }}
        >
          Cảnh báo & Thiết bị
        </Text>

        {session.status === "loading" || session.status === "locked" ? (
          <View testID="s17-loading-skeleton" style={{ gap: spacing[3] }}>
            <SkeletonShimmer height={48} />
            <SkeletonShimmer height={140} />
          </View>
        ) : session.status === "guest" ? (
          <View testID="s17-guest-auth-cta" style={{ gap: spacing[3] }}>
            <EmptyState
              testID="s17-guest-empty"
              icon={<BellIcon size={22} color={colors.ink.muted} />}
              title="Đăng nhập để quản lý cảnh báo"
              description="Theo dõi hộp thư cảnh báo BCTC, thay đổi nhóm cảnh báo rủi ro, ngưỡng Merton DTD và đăng ký thông báo đẩy trên thiết bị của bạn."
            />
            <Button
              testID="s17-guest-login-btn"
              title="Đăng nhập tài khoản"
              variant="primary"
              onPress={() => router.push("/(auth)/login" as Href)}
            />
          </View>
        ) : (
          <View style={{ gap: spacing[3] }}>
            <SegmentedTabs
              testID="s17-s18-tabs"
              options={tabOptions}
              value={activeTab}
              onChange={setActiveTab}
            />

            {activeTab === "inbox" ? (
              <AlertsInboxTab enabled={isAuthenticated} />
            ) : (
              <AlertsChannelsTab enabled={isAuthenticated} refreshEpoch={refreshEpoch} />
            )}
          </View>
        )}

        <LegalFooter showLaws />
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
    minWidth: 0,
  },
});
