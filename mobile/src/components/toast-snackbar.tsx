import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import Animated, {
  Easing,
  cancelAnimation,
  useAnimatedStyle,
  useSharedValue,
  withTiming,
} from "react-native-reanimated";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { sanitizeTextVi } from "@/compliance/legal";
import { useReducedMotion, useTheme } from "@/theme/theme-context";
import { AlertTriangleIcon, CheckCircleIcon, CloseIcon, FileCheckIcon } from "./icons";

export type ToastTone = "info" | "success" | "error";

export interface ToastContextValue {
  showToast: (msg: string, tone?: ToastTone) => void;
  dismissToast: () => void;
}

interface ActiveToast {
  readonly id: number;
  readonly message: string;
  readonly tone: ToastTone;
}

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };
const TOAST_DURATION_MS = 3200;
const EASE_OUT = Easing.bezier(0.23, 1, 0.32, 1);

const ToastContext = createContext<ToastContextValue | null>(null);

export interface ToastProviderProps {
  readonly children: React.ReactNode;
}

export function ToastProvider({ children }: ToastProviderProps): React.ReactElement {
  const { colors, platform, radius, spacing, typography, zIndex } = useTheme();
  const reducedMotion = useReducedMotion();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const [activeToast, setActiveToast] = useState<ActiveToast | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const seqRef = useRef(0);

  const translateY = useSharedValue(reducedMotion ? 0 : 12);
  const scale = useSharedValue(reducedMotion ? 1 : 0.97);
  const opacity = useSharedValue(reducedMotion ? 1 : 0);

  const dismissToast = useCallback(() => {
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    setActiveToast(null);
  }, []);

  const showToast = useCallback(
    (msg: string, tone: ToastTone = "info") => {
      const cleaned = sanitizeTextVi(msg);
      if (!cleaned) return;
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
      }
      seqRef.current += 1;
      const toastId = seqRef.current;
      setActiveToast({ id: toastId, message: cleaned, tone });
      timerRef.current = setTimeout(() => {
        timerRef.current = null;
        setActiveToast((curr) => (curr?.id === toastId ? null : curr));
      }, TOAST_DURATION_MS);
    },
    [],
  );

  const activeToastId = activeToast?.id ?? null;

  useEffect(() => {
    if (activeToastId === null) {
      cancelAnimation(translateY);
      cancelAnimation(scale);
      cancelAnimation(opacity);
      return;
    }

    if (reducedMotion) {
      cancelAnimation(translateY);
      cancelAnimation(scale);
      cancelAnimation(opacity);
      translateY.set(0);
      scale.set(1);
      opacity.set(1);
      return;
    }

    cancelAnimation(translateY);
    cancelAnimation(scale);
    cancelAnimation(opacity);
    translateY.set(12);
    scale.set(0.97);
    opacity.set(0);

    const timingConfig = { duration: 200, easing: EASE_OUT };
    translateY.set(withTiming(0, timingConfig));
    scale.set(withTiming(1, timingConfig));
    opacity.set(withTiming(1, timingConfig));

    return () => {
      cancelAnimation(translateY);
      cancelAnimation(scale);
      cancelAnimation(opacity);
    };
  }, [activeToastId, opacity, reducedMotion, scale, translateY]);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      cancelAnimation(translateY);
      cancelAnimation(scale);
      cancelAnimation(opacity);
    };
  }, [opacity, scale, translateY]);

  const toastAnimatedStyle = useAnimatedStyle(() => ({
    opacity: opacity.get(),
    transform: [{ translateY: translateY.get() }, { scale: scale.get() }],
  }));

  const value = useMemo<ToastContextValue>(
    () => ({ showToast, dismissToast }),
    [dismissToast, showToast],
  );

  const resolveColors = (tone: ToastTone) => {
    if (tone === "success") {
      return {
        bg: colors.risk.lowSoft,
        fg: colors.risk.low,
        border: colors.risk.low,
      };
    }
    if (tone === "error") {
      return {
        bg: colors.risk.highSoft,
        fg: colors.risk.high,
        border: colors.risk.high,
      };
    }
    return {
      bg: colors.surface.surface,
      fg: colors.brand.accentInk,
      border: colors.border.strong,
    };
  };

  const palette = activeToast ? resolveColors(activeToast.tone) : null;

  return (
    <ToastContext.Provider value={value}>
      {children}
      {activeToast && palette ? (
        <View
          pointerEvents="box-none"
          style={[
            styles.viewportAnchor,
            {
              bottom: insets.bottom + platform.chrome.tabBarHeight + spacing[3],
              paddingHorizontal: spacing[4],
              zIndex: zIndex.toast,
            },
          ]}
        >
          <Animated.View
            testID="toast-snackbar"
            accessibilityRole="alert"
            accessibilityLiveRegion="polite"
            style={[
              styles.toastCard,
              {
                backgroundColor: palette.bg,
                borderColor: palette.border,
                borderRadius: radius.lg,
                paddingVertical: spacing["2_5"],
                paddingLeft: spacing[3],
                paddingRight: spacing[1],
                gap: spacing[2],
              },
              toastAnimatedStyle,
            ]}
          >
            {activeToast.tone === "success" ? (
              <CheckCircleIcon size={18} color={palette.fg} />
            ) : activeToast.tone === "error" ? (
              <AlertTriangleIcon size={18} color={palette.fg} />
            ) : (
              <FileCheckIcon size={18} color={palette.fg} />
            )}

            <Text
              style={[
                styles.toastText,
                {
                  color: activeToast.tone === "info" ? colors.ink.primary : palette.fg,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.bodyCompact.fontSize,
                  lineHeight: typography.scale.bodyCompact.lineHeight,
                  fontWeight: "600",
                },
              ]}
            >
              {activeToast.message}
            </Text>

            <Pressable
              testID="toast-dismiss-btn"
              onPress={dismissToast}
              accessibilityRole="button"
              accessibilityLabel="Đóng thông báo"
              style={({ pressed }) => [
                styles.closeBtn,
                {
                  borderRadius: radius.md,
                  backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                },
              ]}
            >
              <CloseIcon size={16} color={colors.ink.muted} />
            </Pressable>
          </Animated.View>
        </View>
      ) : null}
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error("useToast must be used within a ToastProvider");
  }
  return ctx;
}

const styles = StyleSheet.create({
  viewportAnchor: {
    position: "absolute",
    left: 0,
    right: 0,
    alignItems: "center",
  },
  toastCard: {
    width: "100%",
    maxWidth: 460,
    minHeight: 48,
    borderWidth: 1,
    borderCurve: "continuous",
    flexDirection: "row",
    alignItems: "center",
  },
  toastText: {
    flex: 1,
    flexShrink: 1,
  },
  closeBtn: {
    width: 44,
    height: 44,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
});
