import React, { useCallback, useContext, useMemo, useState } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";
import { useQueryClient } from "@tanstack/react-query";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { ApiError } from "@/api/client";
import {
  ALERTS_DEVICES_QUERY_KEY,
  ALERTS_NOTIFICATIONS_QUERY_KEY,
  ALERTS_SUBSCRIPTION_QUERY_KEY,
  AUTH_ME_QUERY_KEY,
  hasActiveAlertConsent,
  useAlertNotificationsQuery,
  useAlertSubscriptionQuery,
  useAuthMeQuery,
  useUpdateAlertConsentMutation,
} from "@/api/queries/alerts";
import { sanitizeClientError } from "@/api/sanitizer";
import { useSession } from "@/auth/session-provider";
import {
  AlertTriangleIcon,
  BellIcon,
  Button,
  ContinuityTopBar,
  EmptyState,
  LegalFooter,
  SegmentedTabs,
  SkeletonShimmer,
  useToast,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { triggerErrorHaptic, triggerPrimaryActionHaptic } from "@/utils/haptics";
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

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

export function AlertsScreen({ initialTab }: AlertsScreenProps): React.ReactElement {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const session = useSession();

  const parsedInitialTab = useMemo(() => parseAlertsScreenTab(initialTab), [initialTab]);
  const [activeTab, setActiveTab] = useState<AlertsScreenTab>(parsedInitialTab);
  const [prevInitialTab, setPrevInitialTab] = useState<AlertsScreenTab>(parsedInitialTab);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshEpoch, setRefreshEpoch] = useState(0);

  if (prevInitialTab !== parsedInitialTab) {
    setPrevInitialTab(parsedInitialTab);
    setActiveTab(parsedInitialTab);
  }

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
  const authMeQuery = useAuthMeQuery({ enabled: isAuthenticated });
  const subscriptionQuery = useAlertSubscriptionQuery({ enabled: isAuthenticated });
  const updateConsentMutation = useUpdateAlertConsentMutation();

  const activeProfile = authMeQuery.data ?? session.user;
  const hasConsent = hasActiveAlertConsent(activeProfile, subscriptionQuery.data);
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

  const handleEnableConsent = useCallback(async () => {
    if (updateConsentMutation.isPending) return;
    try {
      await updateConsentMutation.mutateAsync(true);
      void triggerPrimaryActionHaptic();
      showToast("Đã bật đồng thuận PDPL cho thông báo cảnh báo rủi ro.", "success");
    } catch (err) {
      void triggerErrorHaptic();
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      showToast(msg, "error");
    }
  }, [showToast, updateConsentMutation]);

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

      <KeyboardAvoidingView
        style={styles.flexOne}
        behavior={
          Platform.OS === "ios"
            ? "padding"
            : Platform.OS === "android"
              ? "height"
              : undefined
        }
      >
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
            paddingBottom: spacing[8] + insets.bottom,
            gap: spacing[3],
          }}
        >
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
              {!hasConsent ? (
                <View
                  testID="s17-pdpl-consent-warning"
                  style={[
                    styles.consentBanner,
                    {
                      backgroundColor: colors.risk.midSoft,
                      borderColor: colors.risk.mid,
                      borderRadius: radius.lg,
                      padding: spacing[3],
                      gap: spacing[2],
                    },
                  ]}
                >
                  <View style={[styles.bannerRow, { gap: spacing[2] }]}>
                    <AlertTriangleIcon size={18} color={colors.risk.mid} />
                    <View style={styles.flexOne}>
                      <Text
                        style={{
                          color: colors.risk.mid,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.label.fontSize,
                          fontWeight: "700",
                        }}
                      >
                        Chưa cấp đồng thuận PDPL cho thông báo cảnh báo
                      </Text>
                      <Text
                        style={{
                          color: colors.ink.primary,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.caption.fontSize,
                          lineHeight: typography.scale.caption.lineHeight,
                          marginTop: 2,
                        }}
                      >
                        Bật đồng thuận xử lý dữ liệu theo Luật 91/2025/QH15 để nhận thông báo đẩy, email hoặc Telegram khi doanh nghiệp đổi nhóm rủi ro.
                      </Text>
                    </View>
                  </View>
                  <Button
                    testID="s17-pdpl-enable-consent-btn"
                    title="Bật đồng thuận PDPL"
                    variant="secondary"
                    size="sm"
                    loading={updateConsentMutation.isPending}
                    onPress={() => {
                      void handleEnableConsent();
                    }}
                  />
                </View>
              ) : null}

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
      </KeyboardAvoidingView>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
    minWidth: 0,
  },
  consentBanner: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  bannerRow: {
    flexDirection: "row",
    alignItems: "flex-start",
  },
});
