import React, { useCallback, useEffect } from "react";
import {
  ActivityIndicator,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
  type Insets,
  type StyleProp,
  type ViewStyle,
} from "react-native";
import Animated, {
  Easing,
  cancelAnimation,
  useAnimatedStyle,
  useSharedValue,
  withTiming,
} from "react-native-reanimated";

import { useReducedMotion, useTheme } from "@/theme/theme-context";

const EASE_OUT = Easing.bezier(0.23, 1, 0.32, 1);

export type ButtonVariant = "primary" | "secondary" | "ghost" | "destructive";
export type ButtonSize = "sm" | "md" | "lg";

export interface ButtonProps {
  readonly title: string;
  readonly onPress?: () => void;
  readonly variant?: ButtonVariant;
  readonly size?: ButtonSize;
  readonly loading?: boolean;
  readonly disabled?: boolean;
  readonly fullWidth?: boolean;
  readonly leftIcon?: React.ReactNode;
  readonly rightIcon?: React.ReactNode;
  readonly style?: StyleProp<ViewStyle>;
  readonly hitSlop?: Insets | number;
  readonly testID?: string;
  readonly accessibilityLabel?: string;
  readonly accessibilityHint?: string;
}

export function Button({
  title,
  onPress,
  variant = "primary",
  size = "md",
  loading = false,
  disabled = false,
  fullWidth = false,
  leftIcon,
  rightIcon,
  style,
  hitSlop,
  testID,
  accessibilityLabel,
  accessibilityHint,
}: ButtonProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const reducedMotion = useReducedMotion();
  const isDisabled = disabled || loading;
  const pressProgress = useSharedValue(0);

  useEffect(() => {
    if (isDisabled || reducedMotion) {
      cancelAnimation(pressProgress);
      pressProgress.set(0);
    }
  }, [isDisabled, pressProgress, reducedMotion]);

  useEffect(() => {
    return () => {
      cancelAnimation(pressProgress);
    };
  }, [pressProgress]);

  const handlePressIn = useCallback(() => {
    if (isDisabled || reducedMotion) return;
    pressProgress.set(
      withTiming(1, {
        duration: 110,
        easing: EASE_OUT,
      }),
    );
  }, [isDisabled, pressProgress, reducedMotion]);

  const handlePressOut = useCallback(() => {
    if (isDisabled || reducedMotion) {
      pressProgress.set(0);
      return;
    }
    pressProgress.set(
      withTiming(0, {
        duration: 110,
        easing: EASE_OUT,
      }),
    );
  }, [isDisabled, pressProgress, reducedMotion]);

  const animatedPressStyle = useAnimatedStyle(() => {
    const progress = pressProgress.get();
    return {
      opacity: 1 - progress * 0.08,
      transform: [{ scale: 1 - progress * 0.018 }],
    };
  });

  const minHeight =
    size === "sm"
      ? 44
      : size === "lg"
        ? 50
        : Platform.OS === "android"
          ? 48
          : 44;

  const horizontalPadding =
    size === "sm" ? spacing[3] : size === "lg" ? spacing[5] : spacing[4];

  const resolveBackground = (pressed: boolean): string => {
    if (isDisabled) {
      if (variant === "ghost") return "transparent";
      return colors.state.disabledBg;
    }
    switch (variant) {
      case "primary":
        return pressed ? colors.brand.primaryHover : colors.brand.primary;
      case "secondary":
        return pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted;
      case "destructive":
        return pressed ? colors.risk.highSoft : colors.surface.surface;
      case "ghost":
      default:
        return pressed ? colors.surface.surfaceHover : "transparent";
    }
  };

  const resolveForeground = (): string => {
    if (isDisabled) {
      return colors.state.disabledFg;
    }
    switch (variant) {
      case "primary":
        return colors.brand.primaryForeground;
      case "destructive":
        return colors.risk.high;
      case "ghost":
        return colors.brand.accentInk;
      case "secondary":
      default:
        return colors.ink.primary;
    }
  };

  const resolveBorderColor = (): string => {
    if (isDisabled) {
      return variant === "ghost" ? "transparent" : colors.border.default;
    }
    switch (variant) {
      case "secondary":
        return colors.border.strong;
      case "destructive":
        return colors.risk.high;
      case "primary":
      case "ghost":
      default:
        return "transparent";
    }
  };

  const fg = resolveForeground();
  const effectiveHitSlop =
    hitSlop ?? (Platform.OS === "android" && size === "sm" ? { top: 2, bottom: 2 } : undefined);

  return (
    <Animated.View
      style={[
        { alignSelf: fullWidth ? "stretch" : "auto" },
        animatedPressStyle,
        style,
      ]}
    >
      <Pressable
        testID={testID}
        disabled={isDisabled}
        onPress={onPress}
        onPressIn={handlePressIn}
        onPressOut={handlePressOut}
        hitSlop={effectiveHitSlop}
        pressRetentionOffset={{ top: 8, bottom: 8, left: 8, right: 8 }}
        accessibilityRole="button"
        accessibilityLabel={accessibilityLabel ?? title}
        accessibilityHint={accessibilityHint}
        accessibilityState={{ disabled: isDisabled, busy: loading }}
        style={({ pressed }) => [
          styles.base,
          {
            minHeight,
            minWidth: 44,
            paddingHorizontal: horizontalPadding,
            backgroundColor: resolveBackground(pressed),
            borderRadius: radius.md,
            borderWidth: variant === "secondary" || variant === "destructive" ? 1 : 0,
            borderColor: resolveBorderColor(),
            alignSelf: "stretch",
          },
        ]}
      >
        {loading ? (
          <View style={[styles.contentRow, { gap: spacing[2] }]}>
            <ActivityIndicator size="small" color={fg} />
            <Text
              numberOfLines={1}
              style={{
                color: fg,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                lineHeight: typography.scale.label.lineHeight,
                fontWeight: "600",
              }}
            >
              {title}
            </Text>
          </View>
        ) : (
          <View style={[styles.contentRow, { gap: spacing[2] }]}>
            {leftIcon}
            <Text
              numberOfLines={1}
              style={{
                color: fg,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize:
                  size === "sm"
                    ? typography.scale.label.fontSize
                    : typography.scale.body.fontSize,
                lineHeight:
                  size === "sm"
                    ? typography.scale.label.lineHeight
                    : typography.scale.body.lineHeight,
                fontWeight: "600",
                textAlign: "center",
              }}
            >
              {title}
            </Text>
            {rightIcon}
          </View>
        )}
      </Pressable>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  base: {
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
  contentRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
  },
});
