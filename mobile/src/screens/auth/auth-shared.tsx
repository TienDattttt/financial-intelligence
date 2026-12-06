import React, { useContext } from "react";
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  type TextInputProps,
  View,
} from "react-native";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";
import Svg, { Circle, Path, Rect } from "react-native-svg";

import { COMPLIANCE_DISCLAIMER_VI } from "@/compliance/legal";
import { useTheme } from "@/theme/theme-context";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

export function BrandShieldIcon({
  size = 28,
  color,
}: {
  readonly size?: number;
  readonly color: string;
}): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M12 2.5L4.5 5.8v5.7c0 4.9 3.2 9.4 7.5 10.7 4.3-1.3 7.5-5.8 7.5-10.7V5.8L12 2.5z"
        stroke={color}
        strokeWidth={1.8}
        strokeLinejoin="round"
      />
      <Path
        d="M8.5 13.5v-2.2M12 13.5V8.5M15.5 13.5v-3.5"
        stroke={color}
        strokeWidth={1.8}
        strokeLinecap="round"
      />
    </Svg>
  );
}

export function BiometricIcon({
  size = 28,
  color,
}: {
  readonly size?: number;
  readonly color: string;
}): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M7 3.5H5A1.5 1.5 0 0 0 3.5 5v2M17 3.5h2A1.5 1.5 0 0 1 20.5 5v2M3.5 17v2A1.5 1.5 0 0 0 5 20.5h2M20.5 17v2a1.5 1.5 0 0 1-1.5 1.5h-2"
        stroke={color}
        strokeWidth={1.8}
        strokeLinecap="round"
      />
      <Path
        d="M9 9.5v1M15 9.5v1M9.5 14.5c.7.9 1.6 1.3 2.5 1.3s1.8-.4 2.5-1.3"
        stroke={color}
        strokeWidth={1.8}
        strokeLinecap="round"
      />
    </Svg>
  );
}

export function EyeIcon({
  size = 18,
  color,
  visible,
}: {
  readonly size?: number;
  readonly color: string;
  readonly visible: boolean;
}): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"
        stroke={color}
        strokeWidth={1.8}
        strokeLinejoin="round"
      />
      <Circle cx={12} cy={12} r={2.8} stroke={color} strokeWidth={1.8} />
      {!visible ? (
        <Path
          d="M4.5 19.5L19.5 4.5"
          stroke={color}
          strokeWidth={1.8}
          strokeLinecap="round"
        />
      ) : null}
    </Svg>
  );
}

export function BackArrowIcon({
  size = 20,
  color,
}: {
  readonly size?: number;
  readonly color: string;
}): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M15 18l-6-6 6-6"
        stroke={color}
        strokeWidth={1.8}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

export function AlertTriangleIcon({
  size = 18,
  color,
}: {
  readonly size?: number;
  readonly color: string;
}): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M12 3.5L2.8 19.5h18.4L12 3.5z"
        stroke={color}
        strokeWidth={1.8}
        strokeLinejoin="round"
      />
      <Path
        d="M12 9.5v4.2M12 16.8h.01"
        stroke={color}
        strokeWidth={1.8}
        strokeLinecap="round"
      />
    </Svg>
  );
}

export function CheckMarkIcon({
  size = 16,
  color,
}: {
  readonly size?: number;
  readonly color: string;
}): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M5 12.5l4.5 4.5L19.5 7"
        stroke={color}
        strokeWidth={1.8}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

export function LockIcon({
  size = 22,
  color,
}: {
  readonly size?: number;
  readonly color: string;
}): React.ReactElement {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Rect
        x={5}
        y={11}
        width={14}
        height={10}
        rx={2.5}
        stroke={color}
        strokeWidth={1.8}
      />
      <Path
        d="M8 11V7.5a4 4 0 0 1 8 0V11"
        stroke={color}
        strokeWidth={1.8}
        strokeLinecap="round"
      />
    </Svg>
  );
}

export function AuthScreenShell({
  children,
}: {
  readonly children: React.ReactNode;
}): React.ReactElement {
  const { colors, spacing } = useTheme();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;

  return (
    <KeyboardAvoidingView
      style={[styles.flex, { backgroundColor: colors.surface.canvas }]}
      behavior="padding"
    >
      <ScrollView
        style={styles.flex}
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={[
          styles.scrollContent,
          {
            paddingTop: insets.top + spacing[4],
            paddingBottom: insets.bottom + spacing[6],
            paddingHorizontal: spacing.semantic.gutterStandard390,
          },
        ]}
      >
        <View style={styles.container}>{children}</View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

export function AuthHeader({
  title,
  subtitle,
  onBack,
  backTestID,
}: {
  readonly title: string;
  readonly subtitle?: string;
  readonly onBack?: () => void;
  readonly backTestID?: string;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  return (
    <View style={[styles.headerWrap, { marginBottom: spacing[4], gap: spacing[2] }]}>
      <View style={[styles.headerRow, { gap: spacing["2_5"] }]}>
        {onBack ? (
          <Pressable
            testID={backTestID}
            onPress={onBack}
            hitSlop={Platform.OS === "android" ? { top: 2, bottom: 2, left: 2, right: 2 } : undefined}
            accessibilityRole="button"
            accessibilityLabel="Quay lại"
            style={({ pressed }) => [
              styles.backButton,
              {
                borderRadius: radius.md,
                borderColor: colors.border.default,
                backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
              },
            ]}
          >
            <BackArrowIcon color={colors.ink.primary} />
          </Pressable>
        ) : (
          <View
            style={[
              styles.brandBadge,
              {
                backgroundColor: colors.brand.primary,
                borderRadius: radius.lg,
              },
            ]}
          >
            <BrandShieldIcon size={20} color={colors.brand.primaryForeground} />
          </View>
        )}
        <View style={styles.headerTextWrap}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.screenTitle.fontSize,
              lineHeight: typography.scale.screenTitle.lineHeight,
              fontWeight: "700",
            }}
          >
            {title}
          </Text>
          {subtitle ? (
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                lineHeight: typography.scale.bodyCompact.lineHeight,
                marginTop: spacing[1] / 2,
              }}
            >
              {subtitle}
            </Text>
          ) : null}
        </View>
      </View>
    </View>
  );
}

export function AuthCard({
  children,
}: {
  readonly children: React.ReactNode;
}): React.ReactElement {
  const { colors, radius, spacing } = useTheme();

  return (
    <View
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.xl,
          padding: spacing.semantic.cardPaddingRelaxed,
          gap: spacing[3],
        },
      ]}
    >
      {children}
    </View>
  );
}

export function AuthBanner({
  message,
  tone,
  testID,
}: {
  readonly message: string;
  readonly tone: "error" | "success" | "info";
  readonly testID?: string;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const bg =
    tone === "error"
      ? colors.risk.highSoft
      : tone === "success"
        ? colors.risk.lowSoft
        : colors.brand.accentSoft;
  const fg =
    tone === "error"
      ? colors.risk.high
      : tone === "success"
        ? colors.risk.low
        : colors.brand.accentInk;

  return (
    <View
      testID={testID}
      accessibilityLiveRegion="polite"
      style={[
        styles.banner,
        {
          backgroundColor: bg,
          borderRadius: radius.md,
          padding: spacing["2_5"],
          gap: spacing[2],
        },
      ]}
    >
      <View style={styles.bannerIconWrap}>
        {tone === "error" ? (
          <AlertTriangleIcon size={16} color={fg} />
        ) : (
          <CheckMarkIcon size={16} color={fg} />
        )}
      </View>
      <Text
        style={[
          styles.bannerText,
          {
            color: fg,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.bodyCompact.fontSize,
            lineHeight: typography.scale.bodyCompact.lineHeight,
          },
        ]}
      >
        {message}
      </Text>
    </View>
  );
}

export interface AuthFieldProps extends Omit<TextInputProps, "style"> {
  readonly label: string;
  readonly errorText?: string | null;
  readonly helperText?: string;
  readonly rightAction?: React.ReactNode;
  readonly monospace?: boolean;
}

export function AuthField({
  label,
  errorText,
  helperText,
  rightAction,
  monospace = false,
  ...inputProps
}: AuthFieldProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  return (
    <View style={{ gap: spacing["1_5"] }}>
      <View style={styles.labelRow}>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.label.fontSize,
            lineHeight: typography.scale.label.lineHeight,
            fontWeight: "600",
          }}
        >
          {label}
        </Text>
        {rightAction}
      </View>
      <TextInput
        {...inputProps}
        placeholderTextColor={colors.ink.subtle}
        style={[
          styles.input,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderColor: errorText ? colors.risk.high : colors.border.strong,
            borderRadius: radius.md,
            color: colors.ink.primary,
            fontFamily: monospace
              ? typography.fontFamily.monoPrimary
              : typography.fontFamily.sansPrimary,
            fontSize: typography.scale.body.fontSize,
            paddingHorizontal: spacing[3],
          },
        ]}
      />
      {errorText ? (
        <Text
          style={{
            color: colors.risk.high,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
          }}
        >
          {errorText}
        </Text>
      ) : helperText ? (
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
          }}
        >
          {helperText}
        </Text>
      ) : null}
    </View>
  );
}

export function AuthButton({
  label,
  onPress,
  variant = "primary",
  loading = false,
  disabled = false,
  testID,
  accessibilityLabel,
}: {
  readonly label: string;
  readonly onPress: () => void;
  readonly variant?: "primary" | "soft" | "ghost" | "destructive";
  readonly loading?: boolean;
  readonly disabled?: boolean;
  readonly testID?: string;
  readonly accessibilityLabel?: string;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const isDisabled = disabled || loading;

  const getBg = (pressed: boolean): string => {
    if (isDisabled && variant === "primary") return colors.state.disabledBg;
    if (variant === "primary") {
      return pressed ? colors.brand.primaryHover : colors.brand.primary;
    }
    if (variant === "soft") {
      return pressed ? colors.surface.surfaceHover : colors.brand.accentSoft;
    }
    if (variant === "destructive") {
      return pressed ? colors.risk.highSoft : colors.surface.surfaceMuted;
    }
    return pressed ? colors.surface.surfaceHover : "transparent";
  };

  const fg =
    isDisabled && variant === "primary"
      ? colors.state.disabledFg
      : variant === "primary"
        ? colors.brand.primaryForeground
        : variant === "destructive"
          ? colors.risk.high
          : colors.brand.accentInk;

  return (
    <Pressable
      testID={testID}
      disabled={isDisabled}
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ disabled: isDisabled, busy: loading }}
      style={({ pressed }) => [
        styles.button,
        {
          backgroundColor: getBg(pressed),
          borderRadius: radius.lg,
          paddingHorizontal: spacing[4],
          borderWidth: variant === "destructive" ? 1 : 0,
          borderColor: variant === "destructive" ? colors.border.default : "transparent",
        },
      ]}
    >
      {loading ? (
        <ActivityIndicator size="small" color={fg} />
      ) : (
        <Text
          style={{
            color: fg,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.body.fontSize,
            fontWeight: "600",
            textAlign: "center",
          }}
        >
          {label}
        </Text>
      )}
    </Pressable>
  );
}

export function AuthLegalDisclaimer(): React.ReactElement {
  const { colors, spacing, typography } = useTheme();

  return (
    <Text
      style={[
        styles.disclaimer,
        {
          color: colors.ink.subtle,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.caption.fontSize,
          lineHeight: typography.scale.caption.lineHeight,
          marginTop: spacing[4],
        },
      ]}
    >
      {COMPLIANCE_DISCLAIMER_VI}
    </Text>
  );
}

const styles = StyleSheet.create({
  flex: {
    flex: 1,
  },
  scrollContent: {
    flexGrow: 1,
    justifyContent: "center",
  },
  container: {
    width: "100%",
    maxWidth: 440,
    alignSelf: "center",
  },
  headerWrap: {
    width: "100%",
  },
  headerRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  headerTextWrap: {
    flex: 1,
    flexShrink: 1,
  },
  backButton: {
    width: 44,
    height: 44,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  brandBadge: {
    width: 40,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
  card: {
    width: "100%",
    borderWidth: 1,
  },
  banner: {
    flexDirection: "row",
    alignItems: "flex-start",
  },
  bannerIconWrap: {
    paddingTop: 2,
  },
  bannerText: {
    flex: 1,
    flexShrink: 1,
    fontWeight: "500",
  },
  labelRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    minHeight: 24,
  },
  input: {
    minHeight: 46,
    borderWidth: 1,
  },
  button: {
    minHeight: 48,
    alignItems: "center",
    justifyContent: "center",
  },
  disclaimer: {
    textAlign: "center",
  },
});
