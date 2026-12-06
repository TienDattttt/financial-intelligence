import React, { Component, useCallback, useContext } from "react";
import {
  Linking,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  useColorScheme,
  View,
} from "react-native";
import { useRouter, type ErrorBoundaryProps } from "expo-router";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { AlertTriangleIcon } from "@/components/icons";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  DARK_COLORS,
  LIGHT_COLORS,
  RADIUS,
  SPACING,
  TYPOGRAPHY,
  type SemanticColorTokens,
} from "@/theme/tokens.generated";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

export const DEFAULT_ROUTE_ERROR_MESSAGE_VI =
  "Đã xảy ra sự cố hiển thị màn hình. Vui lòng thử tải lại hoặc quay về Tổng quan.";

interface SecondaryHomeButtonProps {
  readonly colors: SemanticColorTokens;
  readonly buttonMinHeight: number;
  readonly onPress: () => void;
}

function SecondaryHomeButton({
  colors,
  buttonMinHeight,
  onPress,
}: SecondaryHomeButtonProps): React.ReactElement {
  return (
    <Pressable
      testID="route-error-home-btn"
      accessibilityRole="button"
      accessibilityLabel="Quay về Tổng quan"
      onPress={onPress}
      pressRetentionOffset={{ top: 8, bottom: 8, left: 8, right: 8 }}
      style={({ pressed }) => [
        styles.button,
        {
          minHeight: buttonMinHeight,
          paddingHorizontal: SPACING[4],
          borderRadius: RADIUS.md,
          borderWidth: 1,
          borderColor: colors.border.strong,
          backgroundColor: pressed
            ? colors.surface.surfaceHover
            : colors.surface.surfaceMuted,
          opacity: pressed ? 0.92 : 1,
        },
      ]}
    >
      <Text
        numberOfLines={1}
        style={{
          color: colors.ink.primary,
          fontFamily: TYPOGRAPHY.fontFamily.sansPrimary,
          fontSize: TYPOGRAPHY.scale.body.fontSize,
          lineHeight: TYPOGRAPHY.scale.body.lineHeight,
          fontWeight: "600",
          textAlign: "center",
        }}
      >
        Quay về Tổng quan
      </Text>
    </Pressable>
  );
}

function openRootFallbackUrl(): void {
  void Linking.openURL("finintel://").catch(() => {
    // Ignore deep-link fallback errors on platforms without custom-scheme registration.
  });
}

function RouterHomeButton({
  colors,
  buttonMinHeight,
}: {
  readonly colors: SemanticColorTokens;
  readonly buttonMinHeight: number;
}): React.ReactElement {
  const router = useRouter();

  const handleGoHome = useCallback(() => {
    try {
      router.replace("/");
    } catch {
      openRootFallbackUrl();
    }
  }, [router]);

  return (
    <SecondaryHomeButton
      colors={colors}
      buttonMinHeight={buttonMinHeight}
      onPress={handleGoHome}
    />
  );
}

interface RouterGuardProps {
  readonly children: React.ReactNode;
  readonly fallback: React.ReactNode;
}

interface RouterGuardState {
  readonly hasError: boolean;
}

class RouterContextGuard extends Component<RouterGuardProps, RouterGuardState> {
  state: RouterGuardState = { hasError: false };

  static getDerivedStateFromError(): RouterGuardState {
    return { hasError: true };
  }

  componentDidCatch(): void {
    // Fallback button handles root recovery when navigation context is unavailable.
  }

  render(): React.ReactNode {
    if (this.state.hasError) {
      return this.props.fallback;
    }
    return this.props.children;
  }
}

export function RouteErrorBoundary({
  retry,
}: ErrorBoundaryProps): React.ReactElement {
  const colorScheme = useColorScheme();
  const colors = colorScheme === "dark" ? DARK_COLORS : LIGHT_COLORS;
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;

  // Never expose raw error.message (runtime internals, paths, SQL, tokens) in user-facing UI.
  const safeMessage = sanitizeTextVi(undefined, DEFAULT_ROUTE_ERROR_MESSAGE_VI);
  const buttonMinHeight = Platform.OS === "android" ? 48 : 44;

  const handleRetry = useCallback(() => {
    try {
      void Promise.resolve(retry()).catch(() => {
        // Ignore retry rejections; boundary remains visible for another attempt.
      });
    } catch {
      // Ignore synchronous retry errors.
    }
  }, [retry]);

  return (
    <View
      testID="route-error-boundary"
      accessibilityRole="alert"
      style={[
        styles.container,
        {
          backgroundColor: colors.surface.canvas,
          paddingTop: insets.top + SPACING[6],
          paddingBottom: insets.bottom + SPACING[6],
          paddingHorizontal: SPACING[4],
        },
      ]}
    >
      <View
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: RADIUS.xl,
            padding: SPACING[6],
            gap: SPACING[3],
          },
        ]}
      >
        <View
          style={[
            styles.iconCircle,
            {
              backgroundColor: colors.risk.highSoft,
              borderRadius: RADIUS.pill,
            },
          ]}
        >
          <AlertTriangleIcon size={24} color={colors.risk.high} />
        </View>

        <Text
          accessibilityRole="header"
          style={{
            color: colors.ink.primary,
            fontFamily: TYPOGRAPHY.fontFamily.sansPrimary,
            fontSize: TYPOGRAPHY.scale.screenTitle.fontSize,
            lineHeight: TYPOGRAPHY.scale.screenTitle.lineHeight,
            fontWeight: "700",
            letterSpacing: TYPOGRAPHY.scale.screenTitle.letterSpacing,
            textAlign: "center",
          }}
        >
          Không thể hiển thị màn hình
        </Text>

        <Text
          testID="route-error-boundary-message"
          selectable
          style={{
            color: colors.ink.muted,
            fontFamily: TYPOGRAPHY.fontFamily.sansPrimary,
            fontSize: TYPOGRAPHY.scale.bodyCompact.fontSize,
            lineHeight: TYPOGRAPHY.scale.bodyCompact.lineHeight,
            textAlign: "center",
          }}
        >
          {safeMessage}
        </Text>

        <View style={[styles.actions, { marginTop: SPACING[2], gap: SPACING[2] }]}>
          <Pressable
            testID="route-error-retry-btn"
            accessibilityRole="button"
            accessibilityLabel="Thử tải lại màn hình"
            onPress={handleRetry}
            pressRetentionOffset={{ top: 8, bottom: 8, left: 8, right: 8 }}
            style={({ pressed }) => [
              styles.button,
              {
                minHeight: buttonMinHeight,
                paddingHorizontal: SPACING[4],
                borderRadius: RADIUS.md,
                backgroundColor: pressed
                  ? colors.brand.primaryHover
                  : colors.brand.primary,
                opacity: pressed ? 0.92 : 1,
              },
            ]}
          >
            <Text
              numberOfLines={1}
              style={{
                color: colors.brand.primaryForeground,
                fontFamily: TYPOGRAPHY.fontFamily.sansPrimary,
                fontSize: TYPOGRAPHY.scale.body.fontSize,
                lineHeight: TYPOGRAPHY.scale.body.lineHeight,
                fontWeight: "600",
                textAlign: "center",
              }}
            >
              Thử lại
            </Text>
          </Pressable>

          <RouterContextGuard
            fallback={
              <SecondaryHomeButton
                colors={colors}
                buttonMinHeight={buttonMinHeight}
                onPress={openRootFallbackUrl}
              />
            }
          >
            <RouterHomeButton colors={colors} buttonMinHeight={buttonMinHeight} />
          </RouterContextGuard>
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  card: {
    width: "100%",
    maxWidth: 420,
    borderWidth: 1,
    borderCurve: "continuous",
    alignItems: "center",
  },
  iconCircle: {
    width: 52,
    height: 52,
    alignItems: "center",
    justifyContent: "center",
  },
  actions: {
    width: "100%",
  },
  button: {
    minWidth: 44,
    width: "100%",
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
});
