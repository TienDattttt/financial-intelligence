import React, { useCallback, useContext, useState } from "react";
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
  ACCOUNT_AUDIT_QUERY_KEY,
  ACCOUNT_PROFILE_QUERY_KEY,
  ACCOUNT_QUOTA_QUERY_KEY,
  ACCOUNT_SESSIONS_QUERY_KEY,
  useAccountProfileQuery,
  useAccountQuotaQuery,
  useAccountSessionsQuery,
  useMyActivityQuery,
} from "@/api/queries/account";
import { useSession } from "@/auth/session-provider";
import {
  Button,
  ContinuityTopBar,
  ErrorRetry,
  LegalFooter,
  ShieldLockIcon,
  SkeletonShimmer,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  PdplConsentsCard,
  ProfileIdentityCard,
} from "./profile-parts";
import {
  PublicLegalLinksCard,
  QuotaUsageCard,
  RecentActivityCard,
} from "./quota-and-activity-section";
import {
  ActiveSessionsCard,
  PasswordChangeCard,
  PdplExportAndDeletionCard,
} from "./security-and-pdpl-section";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

export function ProfileScreen(): React.ReactElement {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, radius, spacing, typography } = useTheme();
  const session = useSession();

  const [refreshing, setRefreshing] = useState(false);

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const isAuthenticated = session.status === "authenticated";

  const profileQuery = useAccountProfileQuery({ enabled: isAuthenticated });
  const quotaQuery = useAccountQuotaQuery({ enabled: isAuthenticated });
  const sessionsQuery = useAccountSessionsQuery({ enabled: isAuthenticated });
  const activityQuery = useMyActivityQuery({ limit: 15, offset: 0, enabled: isAuthenticated });

  const activeProfile = profileQuery.data ?? session.user;

  const handleRefresh = useCallback(async () => {
    if (!isAuthenticated) return;
    setRefreshing(true);
    try {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ACCOUNT_PROFILE_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: ACCOUNT_QUOTA_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: ACCOUNT_SESSIONS_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: ACCOUNT_AUDIT_QUERY_KEY }),
        session.refreshProfile(),
      ]);
    } finally {
      setRefreshing(false);
    }
  }, [isAuthenticated, queryClient, session]);

  return (
    <View style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar variant="push" title="Tài khoản & Dữ liệu PDPL" />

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
          contentInsetAdjustmentBehavior="automatic"
          keyboardShouldPersistTaps="handled"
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
        {session.status === "loading" ? (
          <View style={{ gap: spacing[3] }}>
            <SkeletonShimmer height={148} />
            <SkeletonShimmer height={164} />
            <SkeletonShimmer height={132} />
          </View>
        ) : !isAuthenticated ? (
          <View style={{ gap: spacing[3] }}>
            <View
              testID="s24-guest-card"
              style={[
                styles.guestCard,
                {
                  backgroundColor: colors.surface.surface,
                  borderColor: colors.border.default,
                  borderRadius: radius.lg,
                  padding: spacing[4],
                  gap: spacing[3],
                },
              ]}
            >
              <View style={[styles.guestHeader, { gap: spacing[2] }]}>
                <View
                  style={[
                    styles.guestBadge,
                    {
                      backgroundColor: colors.brand.accentSoft,
                      borderRadius: radius.pill,
                    },
                  ]}
                >
                  <ShieldLockIcon size={20} color={colors.brand.accentInk} />
                </View>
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
                    Đăng nhập để quản lý Tài khoản & PDPL
                  </Text>
                  <Text
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.bodyCompact.fontSize,
                      lineHeight: typography.scale.bodyCompact.lineHeight,
                      marginTop: 4,
                    }}
                  >
                    Xem hạn mức hằng ngày, quản lý đồng thuận dữ liệu cá nhân, kiểm tra phiên thiết bị và tải bản sao dữ liệu JSON theo Luật 91/2025/QH15.
                  </Text>
                </View>
              </View>

              <Button
                testID="s24-guest-login-btn"
                title="Đăng nhập / Đăng ký tài khoản"
                variant="primary"
                onPress={() => router.push("/(auth)/login" as Href)}
              />
            </View>

            <PublicLegalLinksCard />
            <LegalFooter showLaws />
          </View>
        ) : (
          <View style={{ gap: spacing[3] }}>
            {profileQuery.isLoading && !activeProfile ? (
              <SkeletonShimmer height={148} />
            ) : profileQuery.isError && !activeProfile ? (
              <ErrorRetry
                message={
                  profileQuery.error instanceof ApiError
                    ? profileQuery.error.message
                    : "Không tải được thông tin hồ sơ tài khoản."
                }
                onRetry={() => {
                  void profileQuery.refetch();
                }}
              />
            ) : activeProfile ? (
              <>
                <ProfileIdentityCard profile={activeProfile} />
                <PdplConsentsCard profile={activeProfile} />
              </>
            ) : null}

            <QuotaUsageCard
              data={quotaQuery.data}
              isLoading={quotaQuery.isLoading}
              isError={quotaQuery.isError}
              errorMessage={
                quotaQuery.error instanceof ApiError
                  ? quotaQuery.error.message
                  : undefined
              }
              onRetry={() => {
                void quotaQuery.refetch();
              }}
            />

            <ActiveSessionsCard
              data={sessionsQuery.data}
              isLoading={sessionsQuery.isLoading}
              isError={sessionsQuery.isError}
              errorMessage={
                sessionsQuery.error instanceof ApiError
                  ? sessionsQuery.error.message
                  : undefined
              }
              onRetry={() => {
                void sessionsQuery.refetch();
              }}
            />

            <RecentActivityCard
              data={activityQuery.data}
              isLoading={activityQuery.isLoading}
              isError={activityQuery.isError}
              errorMessage={
                activityQuery.error instanceof ApiError
                  ? activityQuery.error.message
                  : undefined
              }
              onRetry={() => {
                void activityQuery.refetch();
              }}
            />

            <PasswordChangeCard hasPassword={activeProfile?.has_password !== false} />
            <PdplExportAndDeletionCard
              hasPassword={activeProfile?.has_password !== false}
              accountEmail={activeProfile?.email ?? ""}
            />
            <PublicLegalLinksCard />
            <LegalFooter showLaws />
          </View>
        )}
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
  guestCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  guestHeader: {
    flexDirection: "row",
    alignItems: "flex-start",
  },
  guestBadge: {
    width: 40,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
});
