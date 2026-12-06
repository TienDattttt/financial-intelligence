import React, { useEffect } from "react";
import {
  StyleSheet,
  Text,
  View,
  type DimensionValue,
  type StyleProp,
  type ViewStyle,
} from "react-native";
import { useRouter, type Href } from "expo-router";
import Animated, {
  Easing,
  cancelAnimation,
  useAnimatedStyle,
  useSharedValue,
  withRepeat,
  withTiming,
} from "react-native-reanimated";

import { useSession } from "@/auth/session-provider";
import { useNetworkStatus } from "@/cache/network-context";
import {
  NEGATIVE_EQUITY_FLAG,
  NEGATIVE_EQUITY_LABEL_VI,
  formatNegativeEquityLabel,
  sanitizeTextVi,
} from "@/compliance/legal";
import { useReducedMotion, useTheme } from "@/theme/theme-context";
import type { components } from "@/types/api.generated";
import { Button } from "./button";
import { AlertTriangleIcon, FileCheckIcon, SearchIcon, ShieldLockIcon } from "./icons";

export type UserRole = components["schemas"]["UserRole"];

export interface SkeletonShimmerProps {
  readonly width?: DimensionValue;
  readonly height?: number;
  readonly borderRadius?: number;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function SkeletonShimmer({
  width = "100%",
  height = 18,
  borderRadius,
  style,
  testID,
}: SkeletonShimmerProps): React.ReactElement {
  const { colors, motion, radius } = useTheme();
  const reducedMotion = useReducedMotion();
  const opacity = useSharedValue(reducedMotion ? 0.78 : 0.55);

  useEffect(() => {
    if (reducedMotion) {
      cancelAnimation(opacity);
      opacity.set(0.78);
      return;
    }

    opacity.set(0.55);
    opacity.set(
      withRepeat(
        withTiming(1, {
          duration: Math.round(motion.duration.skeletonShimmer / 2),
          easing: Easing.inOut(Easing.ease),
        }),
        -1,
        true,
      ),
    );

    return () => {
      cancelAnimation(opacity);
    };
  }, [motion.duration.skeletonShimmer, opacity, reducedMotion]);

  const animatedStyle = useAnimatedStyle(() => ({
    opacity: opacity.get(),
  }));

  return (
    <Animated.View
      testID={testID ?? "skeleton-shimmer"}
      accessibilityLabel="Đang tải dữ liệu"
      style={[
        {
          width,
          height,
          borderRadius: borderRadius ?? radius.md,
          borderCurve: "continuous",
          backgroundColor: colors.surface.surfaceMuted,
        },
        animatedStyle,
        style,
      ]}
    />
  );
}

export interface EmptyStateProps {
  readonly title: string;
  readonly description?: string;
  readonly actionLabel?: string;
  readonly onAction?: () => void;
  readonly icon?: React.ReactNode;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function EmptyState({
  title,
  description,
  actionLabel,
  onAction,
  icon,
  style,
  testID,
}: EmptyStateProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  return (
    <View
      testID={testID ?? "empty-state"}
      style={[
        styles.centerBlock,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[6],
          gap: spacing["2_5"],
        },
        style,
      ]}
    >
      <View
        style={[
          styles.iconCircle,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderRadius: radius.pill,
          },
        ]}
      >
        {icon ?? <SearchIcon size={22} color={colors.ink.muted} />}
      </View>

      <Text
        style={{
          color: colors.ink.primary,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.sectionTitle.fontSize,
          lineHeight: typography.scale.sectionTitle.lineHeight,
          fontWeight: "600",
          textAlign: "center",
        }}
      >
        {title}
      </Text>

      {description ? (
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.bodyCompact.fontSize,
            lineHeight: typography.scale.bodyCompact.lineHeight,
            textAlign: "center",
          }}
        >
          {description}
        </Text>
      ) : null}

      {actionLabel && onAction ? (
        <Button
          testID={testID ? `${testID}-action` : undefined}
          title={actionLabel}
          variant="secondary"
          size="sm"
          onPress={onAction}
        />
      ) : null}
    </View>
  );
}

export interface ErrorRetryProps {
  readonly title?: string;
  readonly message: string;
  readonly retryLabel?: string;
  readonly onRetry?: () => void;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function ErrorRetry({
  title = "Không thể tải dữ liệu",
  message,
  retryLabel = "Thử lại",
  onRetry,
  style,
  testID,
}: ErrorRetryProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const safeMessage = sanitizeTextVi(message, "Đã xảy ra sự cố kết nối. Vui lòng thử lại.");

  return (
    <View
      testID={testID ?? "error-retry"}
      accessibilityRole="alert"
      style={[
        styles.centerBlock,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[5],
          gap: spacing["2_5"],
        },
        style,
      ]}
    >
      <View
        style={[
          styles.iconCircle,
          {
            backgroundColor: colors.risk.highSoft,
            borderRadius: radius.pill,
          },
        ]}
      >
        <AlertTriangleIcon size={22} color={colors.risk.high} />
      </View>

      <Text
        style={{
          color: colors.ink.primary,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.sectionTitle.fontSize,
          lineHeight: typography.scale.sectionTitle.lineHeight,
          fontWeight: "600",
          textAlign: "center",
        }}
      >
        {title}
      </Text>

      <Text
        selectable
        style={{
          color: colors.ink.muted,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.bodyCompact.fontSize,
          lineHeight: typography.scale.bodyCompact.lineHeight,
          textAlign: "center",
        }}
      >
        {safeMessage}
      </Text>

      {onRetry ? (
        <Button
          testID={testID ? `${testID}-retry` : "error-retry-btn"}
          title={retryLabel}
          variant="secondary"
          size="sm"
          onPress={onRetry}
        />
      ) : null}
    </View>
  );
}

export interface OfflineStaleBannerProps {
  readonly forceVisible?: boolean;
  readonly lastUpdatedLabel?: string | null;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function OfflineStaleBanner({
  forceVisible = false,
  lastUpdatedLabel,
  style,
  testID,
}: OfflineStaleBannerProps): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();
  const network = useNetworkStatus();

  const isOffline = forceVisible || !network.isConnected || network.isOffline;
  if (!isOffline) {
    return null;
  }

  return (
    <View
      testID={testID ?? "offline-stale-banner"}
      accessibilityRole="alert"
      accessibilityLiveRegion="polite"
      style={[
        styles.bannerRow,
        {
          backgroundColor: colors.risk.midSoft,
          borderColor: colors.border.strong,
          borderRadius: radius.md,
          paddingVertical: spacing[2],
          paddingHorizontal: spacing[3],
          gap: spacing[2],
        },
        style,
      ]}
    >
      <View style={styles.bannerIconWrap}>
        <AlertTriangleIcon size={16} color={colors.risk.mid} />
      </View>
      <View style={styles.bannerTextCol}>
        <Text
          style={{
            color: colors.risk.mid,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.label.fontSize,
            lineHeight: typography.scale.label.lineHeight,
            fontWeight: "600",
          }}
        >
          Đang ngoại tuyến · Chỉ hiển thị dữ liệu công khai đã lưu trên thiết bị
        </Text>
        {lastUpdatedLabel ? (
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              lineHeight: typography.scale.caption.lineHeight,
            }}
          >
            {`Bản lưu gần nhất: ${lastUpdatedLabel}`}
          </Text>
        ) : null}
      </View>
    </View>
  );
}

const ROLE_LABELS_VI: Record<UserRole, string> = {
  USER: "Nhà đầu tư",
  RESEARCHER: "Nhà nghiên cứu",
  INTERNAL_OPS: "Vận hành nội bộ",
};

export interface PermissionGateProps {
  readonly allowedRoles: readonly UserRole[];
  readonly children: React.ReactNode;
  readonly fallbackTitle?: string;
  readonly fallbackDescription?: string;
  readonly onPressLogin?: () => void;
  readonly testID?: string;
}

export function PermissionGate({
  allowedRoles,
  children,
  fallbackTitle,
  fallbackDescription,
  onPressLogin,
  testID,
}: PermissionGateProps): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const session = useSession();

  if (session.status === "loading") {
    return (
      <View style={{ padding: spacing[4], gap: spacing[2] }}>
        <SkeletonShimmer height={28} width="60%" />
        <SkeletonShimmer height={80} />
      </View>
    );
  }

  const currentRole = session.status === "authenticated" ? session.user?.role ?? null : null;
  if (currentRole && allowedRoles.includes(currentRole)) {
    return <>{children}</>;
  }

  const requiredLabels = allowedRoles.map((role) => ROLE_LABELS_VI[role]).join(" hoặc ");
  const isGuest = session.status === "guest";
  const resolvedTitle =
    fallbackTitle ??
    (isGuest ? "Vui lòng đăng nhập để sử dụng phân hệ này" : "Quyền truy cập bị giới hạn");
  const resolvedDescription =
    fallbackDescription ??
    (isGuest
      ? `Tính năng này dành cho tài khoản vai trò ${requiredLabels}.`
      : `Tài khoản hiện tại (${currentRole ? ROLE_LABELS_VI[currentRole] : "Khách"}) chưa được cấp quyền ${requiredLabels}.`);

  return (
    <View
      testID={testID ?? "permission-gate-denied"}
      accessibilityRole="alert"
      style={[
        styles.centerBlock,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[5],
          gap: spacing["2_5"],
        },
      ]}
    >
      <View
        style={[
          styles.iconCircle,
          {
            backgroundColor: colors.brand.accentSoft,
            borderRadius: radius.pill,
          },
        ]}
      >
        <ShieldLockIcon size={22} color={colors.brand.accentInk} />
      </View>

      <Text
        style={{
          color: colors.ink.primary,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.sectionTitle.fontSize,
          lineHeight: typography.scale.sectionTitle.lineHeight,
          fontWeight: "600",
          textAlign: "center",
        }}
      >
        {resolvedTitle}
      </Text>

      <Text
        style={{
          color: colors.ink.muted,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.bodyCompact.fontSize,
          lineHeight: typography.scale.bodyCompact.lineHeight,
          textAlign: "center",
        }}
      >
        {resolvedDescription}
      </Text>

      {isGuest ? (
        <Button
          testID="permission-gate-login-btn"
          title="Đăng nhập tài khoản"
          variant="primary"
          size="sm"
          onPress={onPressLogin ?? (() => router.push("/(auth)/login" as Href))}
        />
      ) : null}
    </View>
  );
}

export interface TT99WarningBannerProps {
  readonly visible?: boolean;
  readonly message?: string;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function TT99WarningBanner({
  visible = true,
  message,
  style,
  testID,
}: TT99WarningBannerProps): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();

  if (!visible) {
    return null;
  }

  return (
    <View
      testID={testID ?? "tt99-warning-banner"}
      style={[
        styles.bannerRow,
        {
          backgroundColor: colors.risk.midSoft,
          borderColor: colors.border.default,
          borderRadius: radius.md,
          padding: spacing[3],
          gap: spacing[2],
        },
        style,
      ]}
    >
      <View style={styles.bannerIconWrap}>
        <AlertTriangleIcon size={16} color={colors.risk.mid} />
      </View>
      <View style={styles.bannerTextCol}>
        <Text
          style={{
            color: colors.risk.mid,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.label.fontSize,
            lineHeight: typography.scale.label.lineHeight,
            fontWeight: "600",
          }}
        >
          Cảnh báo giao thời chuẩn mực kế toán (TT200/2014 → TT99/2025)
        </Text>
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.bodyCompact.fontSize,
            lineHeight: typography.scale.bodyCompact.lineHeight,
            marginTop: 2,
          }}
        >
          {message ??
            "Chuỗi báo cáo có chuyển đổi phân loại giữa Thông tư 200/2014 và Thông tư 99/2025/TT-BTC; các chỉ tiêu gắn nhãn không so sánh trực tiếp theo dữ liệu chuyển đổi chuẩn mực."}
        </Text>
      </View>
    </View>
  );
}

export interface NegativeEquityNoteProps {
  readonly flag?: string | null;
  readonly metricName?: string;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function NegativeEquityNote({
  flag = NEGATIVE_EQUITY_FLAG,
  metricName = "ROE / P/B",
  style,
  testID,
}: NegativeEquityNoteProps): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();
  const label = formatNegativeEquityLabel(flag);

  if (!label) {
    return null;
  }

  return (
    <View
      testID={testID ?? "negative-equity-note"}
      style={[
        styles.bannerRow,
        {
          backgroundColor: colors.surface.surfaceMuted,
          borderColor: colors.border.default,
          borderRadius: radius.md,
          padding: spacing["2_5"],
          gap: spacing[2],
        },
        style,
      ]}
    >
      <View style={styles.bannerIconWrap}>
        <FileCheckIcon size={15} color={colors.risk.mid} />
      </View>
      <View style={styles.bannerTextCol}>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.label.fontSize,
            fontWeight: "600",
          }}
        >
          {`${metricName}: ${NEGATIVE_EQUITY_LABEL_VI}`}
        </Text>
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
          }}
        >
          Vốn chủ sở hữu âm hoặc bằng 0 theo cờ kiểm soát từ hệ thống; không tự suy diễn tỷ số trên mẫu số âm.
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  centerBlock: {
    borderWidth: 1,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
  iconCircle: {
    width: 44,
    height: 44,
    alignItems: "center",
    justifyContent: "center",
  },
  bannerRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    borderWidth: 1,
    borderCurve: "continuous",
  },
  bannerIconWrap: {
    paddingTop: 2,
  },
  bannerTextCol: {
    flex: 1,
    flexShrink: 1,
    minWidth: 0,
  },
});
