import React, { useCallback, useMemo, useState } from "react";
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";

import { useAlertNotificationsQuery } from "@/api/queries/alerts";
import { useSession } from "@/auth/session-provider";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  Button,
  ChevronRightIcon,
  ContinuityTopBar,
  LegalFooter,
  SegmentedTabs,
  SkeletonShimmer,
  useToast,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import type { ThemePreference } from "@/theme/tokens.generated";
import type { components } from "@/types/api.generated";
import { TABULAR_NUMS_STYLE, formatIntegerVi } from "@/utils/format-vn";
import { triggerPrimaryActionHaptic } from "@/utils/haptics";

type UserRole = components["schemas"]["UserRole"];

interface DirectoryEntry {
  readonly id: string;
  readonly route: string;
  readonly title: string;
  readonly subtitle: string;
  readonly testID: string;
  readonly badge?: string;
}

const THEME_OPTIONS: readonly TabOption<ThemePreference>[] = [
  { key: "system", label: "Hệ thống", testID: "s26-theme-system" },
  { key: "light", label: "Sáng", testID: "s26-theme-light" },
  { key: "dark", label: "Tối", testID: "s26-theme-dark" },
];

const ROLE_LABELS_VI: Record<UserRole, string> = {
  USER: "Nhà đầu tư",
  RESEARCHER: "Nhà nghiên cứu",
  INTERNAL_OPS: "Vận hành nội bộ",
};

const STANDARD_DIRECTORY_ENTRIES: readonly DirectoryEntry[] = [
  {
    id: "alerts",
    route: "/alerts",
    title: "Cảnh báo & Thiết bị Push",
    subtitle: "Quy tắc cảnh báo định lượng, hộp thư thông báo và thiết bị nhận tin.",
    testID: "s26-link-alerts",
  },
  {
    id: "compare",
    route: "/compare",
    title: "So sánh 2–5 Doanh nghiệp",
    subtitle: "Đối chiếu chỉ tiêu tài chính, rủi ro và tỷ số theo cùng kỳ báo cáo.",
    testID: "s26-link-compare",
  },
  {
    id: "stress-test",
    route: "/stress-test",
    title: "Stress-Test Vĩ mô",
    subtitle: "Mô phỏng độ nhạy lãi suất, tỷ giá và thanh khoản theo cấu trúc bảng cân đối.",
    testID: "s26-link-stress-test",
  },
  {
    id: "private-scoring",
    route: "/private-scoring",
    title: "Chấm điểm DN Chưa niêm yết",
    subtitle: "Ước tính nhóm cảnh báo rủi ro định lượng cho doanh nghiệp ngoài sàn.",
    testID: "s26-link-private-scoring",
    badge: "Nhà nghiên cứu",
  },
  {
    id: "investigations",
    route: "/investigations",
    title: "Lịch sử Điều tra Forensic",
    subtitle: "Danh sách phiên điều tra định lượng đa bước và kết luận kiểm toán.",
    testID: "s26-link-investigations",
    badge: "Nhà nghiên cứu",
  },
  {
    id: "methodology",
    route: "/methodology",
    title: "Phương pháp luận & Từ điển",
    subtitle: "Công thức kiểm chứng, ngưỡng mô hình và chuẩn mực chuyển đổi TT200/TT99.",
    testID: "s26-link-methodology",
  },
  {
    id: "developers",
    route: "/developers",
    title: "Nhà phát triển & API B2B",
    subtitle: "Khóa API tích hợp hệ thống, hạn mức truy vấn và kiểm thử Webhook.",
    testID: "s26-link-developers",
    badge: "Nhà nghiên cứu",
  },
  {
    id: "profile",
    route: "/profile",
    title: "Tài khoản & Dữ liệu PDPL",
    subtitle: "Quản lý phiên đăng nhập, đồng thuận dữ liệu cá nhân và nhật ký hoạt động.",
    testID: "s26-link-profile",
  },
];

const OPS_QA_ENTRY: DirectoryEntry = {
  id: "ops-qa",
  route: "/ops/qa",
  title: "Hàng đợi Kiểm soát Chất lượng",
  subtitle: "Rà soát phiếu kiểm định dữ liệu, gán xử lý và phê duyệt hiệu chỉnh nội bộ.",
  testID: "s26-link-ops-qa",
  badge: "Nội bộ",
};

export function MoreScreen(): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const { colors, platform, preference, radius, setPreference, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const session = useSession();
  const [signingOut, setSigningOut] = useState(false);

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const isAuthenticated = session.status === "authenticated" && Boolean(session.user);
  const isInternalOps =
    session.status === "authenticated" && session.user?.role === "INTERNAL_OPS";
  const unreadAlertsQuery = useAlertNotificationsQuery({
    unreadOnly: false,
    limit: 1,
    offset: 0,
    enabled: isAuthenticated,
  });
  const unreadAlertsCount = isAuthenticated
    ? (unreadAlertsQuery.data?.unread_count ?? 0)
    : 0;

  const directoryEntries = useMemo<readonly DirectoryEntry[]>(() => {
    if (isInternalOps) {
      return [...STANDARD_DIRECTORY_ENTRIES, OPS_QA_ENTRY];
    }
    return STANDARD_DIRECTORY_ENTRIES;
  }, [isInternalOps]);

  const handleNavigate = useCallback(
    (route: string) => {
      void triggerPrimaryActionHaptic();
      router.push(route as Href);
    },
    [router],
  );

  const handleSignOut = useCallback(async () => {
    if (signingOut) return;
    setSigningOut(true);
    try {
      await session.signOut();
      showToast("Đã đăng xuất an toàn khỏi thiết bị.", "info");
    } finally {
      setSigningOut(false);
    }
  }, [session, showToast, signingOut]);

  return (
    <View style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar variant="root" unreadAlertsCount={unreadAlertsCount} />

      <ScrollView
        style={styles.flexOne}
        contentInsetAdjustmentBehavior="automatic"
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
          Danh mục & Công cụ
        </Text>

        {session.status === "loading" ? (
          <SkeletonShimmer height={104} />
        ) : (
          <View
            testID="s26-account-card"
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
            {isAuthenticated && session.user ? (
              <>
                <View style={styles.accountHeaderRow}>
                  <View style={styles.flexOne}>
                    <Text
                      numberOfLines={1}
                      style={{
                        color: colors.ink.primary,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.sectionTitle.fontSize,
                        lineHeight: typography.scale.sectionTitle.lineHeight,
                        fontWeight: "700",
                      }}
                    >
                      {sanitizeTextVi(session.user.display_name, session.user.email)}
                    </Text>
                    <Text
                      selectable
                      numberOfLines={1}
                      style={{
                        color: colors.ink.muted,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.bodyCompact.fontSize,
                        lineHeight: typography.scale.bodyCompact.lineHeight,
                      }}
                    >
                      {session.user.email}
                    </Text>
                  </View>

                  <View
                    style={[
                      styles.rolePill,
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
                      {ROLE_LABELS_VI[session.user.role]}
                    </Text>
                  </View>
                </View>

                <View style={styles.accountActionRow}>
                  <Button
                    testID="s26-signout-btn"
                    title="Đăng xuất"
                    variant="secondary"
                    size="sm"
                    loading={signingOut}
                    onPress={() => {
                      void handleSignOut();
                    }}
                  />
                </View>
              </>
            ) : (
              <>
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
                    Chế độ Khách · Dữ liệu công khai
                  </Text>
                  <Text
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.bodyCompact.fontSize,
                      lineHeight: typography.scale.bodyCompact.lineHeight,
                    }}
                  >
                    Đăng nhập để đồng bộ Watchlist, Ghi chú phân tích và quản lý cảnh báo định lượng trên nhiều thiết bị.
                  </Text>
                </View>

                <View style={styles.accountActionRow}>
                  <Button
                    testID="s26-login-btn"
                    title="Đăng nhập"
                    variant="primary"
                    size="sm"
                    onPress={() => handleNavigate("/(auth)/login")}
                  />
                </View>
              </>
            )}
          </View>
        )}

        <View
          style={[
            styles.card,
            {
              backgroundColor: colors.surface.surface,
              borderColor: colors.border.default,
              borderRadius: radius.lg,
              padding: spacing[4],
              gap: spacing[2],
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
            Giao diện hiển thị
          </Text>
          <SegmentedTabs
            testID="s26-theme-selector"
            options={THEME_OPTIONS}
            value={preference}
            onChange={setPreference}
          />
        </View>

        <View
          testID="s26-directory-list"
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
          {directoryEntries.map((entry, index) => {
            const isLast = index === directoryEntries.length - 1;
            return (
              <Pressable
                key={entry.id}
                testID={entry.testID}
                onPress={() => handleNavigate(entry.route)}
                accessibilityRole="button"
                accessibilityLabel={entry.title}
                style={({ pressed }) => [
                  styles.directoryRow,
                  {
                    paddingHorizontal: spacing[4],
                    paddingVertical: spacing[3],
                    gap: spacing[2],
                    borderBottomWidth: isLast ? 0 : StyleSheet.hairlineWidth,
                    borderBottomColor: colors.border.default,
                    backgroundColor: pressed
                      ? colors.surface.surfaceHover
                      : colors.surface.surface,
                  },
                ]}
              >
                <View style={styles.flexOne}>
                  <View style={[styles.directoryTitleRow, { gap: spacing[2] }]}>
                    <Text
                      style={{
                        color: colors.ink.primary,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.body.fontSize,
                        lineHeight: typography.scale.body.lineHeight,
                        fontWeight: "600",
                        flexShrink: 1,
                      }}
                    >
                      {entry.title}
                    </Text>
                    {entry.id === "alerts" && unreadAlertsCount > 0 ? (
                      <View
                        testID="s26-alerts-unread-badge"
                        style={[
                          styles.entryBadge,
                          {
                            backgroundColor: colors.risk.highSoft,
                            borderColor: colors.risk.high,
                            borderRadius: radius.pill,
                            paddingHorizontal: spacing[2],
                            paddingVertical: 2,
                          },
                        ]}
                      >
                        <Text
                          style={[
                            TABULAR_NUMS_STYLE,
                            {
                              color: colors.risk.high,
                              fontFamily: typography.fontFamily.monoPrimary,
                              fontSize: typography.scale.caption.fontSize,
                              fontWeight: "700",
                            },
                          ]}
                        >
                          {`${formatIntegerVi(unreadAlertsCount)} chưa đọc`}
                        </Text>
                      </View>
                    ) : entry.badge ? (
                      <View
                        style={[
                          styles.entryBadge,
                          {
                            backgroundColor: colors.surface.surfaceMuted,
                            borderColor: colors.border.default,
                            borderRadius: radius.sm,
                            paddingHorizontal: spacing["1_5"],
                            paddingVertical: 2,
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
                          {entry.badge}
                        </Text>
                      </View>
                    ) : null}
                  </View>
                  <Text
                    numberOfLines={2}
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      lineHeight: typography.scale.caption.lineHeight,
                      marginTop: 2,
                    }}
                  >
                    {entry.subtitle}
                  </Text>
                </View>

                <ChevronRightIcon size={18} color={colors.ink.subtle} />
              </Pressable>
            );
          })}
        </View>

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
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  accountHeaderRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: 10,
  },
  rolePill: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  accountActionRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  directoryRow: {
    minHeight: 60,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  directoryTitleRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
  },
  entryBadge: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
