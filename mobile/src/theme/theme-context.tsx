import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { AccessibilityInfo, Platform, useColorScheme } from "react-native";

import {
  DARK_COLORS,
  ELEVATION,
  LIGHT_COLORS,
  MOTION_TOKENS,
  PLATFORM_TOKENS,
  RADIUS,
  SPACING,
  TYPOGRAPHY,
  Z_INDEX,
  type ElevationTokens,
  type MotionTokens,
  type PlatformTokens,
  type RadiusTokens,
  type ResolvedThemeMode,
  type SemanticColorTokens,
  type SpacingTokens,
  type ThemePreference,
  type TypographyTokens,
  type ZIndexTokens,
} from "./tokens.generated";

export interface ThemeContextValue {
  mode: ResolvedThemeMode;
  preference: ThemePreference;
  colors: SemanticColorTokens;
  spacing: SpacingTokens;
  radius: RadiusTokens;
  typography: TypographyTokens;
  elevation: ElevationTokens["light"] | ElevationTokens["dark"];
  platform: PlatformTokens;
  motion: MotionTokens;
  zIndex: ZIndexTokens;
  reducedMotion: boolean;
  setPreference: (preference: ThemePreference) => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

function readInitialReducedMotion(): boolean {
  if (
    Platform.OS === "web" &&
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function"
  ) {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }
  return false;
}

function useSystemReducedMotion(enabled: boolean): boolean {
  const [reducedMotion, setReducedMotion] = useState<boolean>(() =>
    enabled ? readInitialReducedMotion() : false,
  );

  useEffect(() => {
    if (!enabled) {
      return;
    }
    let active = true;

    if (
      Platform.OS === "web" &&
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function"
    ) {
      const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
      setReducedMotion(mq.matches);
      const onChange = (event: MediaQueryListEvent) => {
        if (active) setReducedMotion(event.matches);
      };
      mq.addEventListener("change", onChange);
      return () => {
        active = false;
        mq.removeEventListener("change", onChange);
      };
    }

    if (typeof AccessibilityInfo?.isReduceMotionEnabled === "function") {
      AccessibilityInfo.isReduceMotionEnabled()
        .then((isEnabled) => {
          const next = Boolean(isEnabled);
          if (active) setReducedMotion((prev) => (prev === next ? prev : next));
        })
        .catch(() => {
          // Keep default false if platform query is unavailable.
        });
    }

    if (typeof AccessibilityInfo?.addEventListener === "function") {
      const subscription = AccessibilityInfo.addEventListener(
        "reduceMotionChanged",
        (isEnabled) => {
          if (active) setReducedMotion(Boolean(isEnabled));
        },
      );
      return () => {
        active = false;
        subscription.remove();
      };
    }

    return () => {
      active = false;
    };
  }, [enabled]);

  return reducedMotion;
}

export interface ThemeProviderProps {
  children: React.ReactNode;
  initialPreference?: ThemePreference;
}

export function ThemeProvider({
  children,
  initialPreference = "system",
}: ThemeProviderProps): React.ReactElement {
  const parentTheme = useContext(ThemeContext);
  const systemColorScheme = useColorScheme();
  const [preference, setPreferenceState] = useState<ThemePreference>(initialPreference);
  const ownReducedMotion = useSystemReducedMotion(parentTheme === null);
  const reducedMotion = parentTheme ? parentTheme.reducedMotion : ownReducedMotion;

  const setPreference = useCallback((next: ThemePreference) => {
    setPreferenceState(next);
  }, []);

  const mode: ResolvedThemeMode = useMemo(() => {
    if (preference === "light" || preference === "dark") {
      return preference;
    }
    return systemColorScheme === "dark" ? "dark" : "light";
  }, [preference, systemColorScheme]);

  const value = useMemo<ThemeContextValue>(() => {
    const isDark = mode === "dark";
    return {
      mode,
      preference,
      colors: isDark ? DARK_COLORS : LIGHT_COLORS,
      spacing: SPACING,
      radius: RADIUS,
      typography: TYPOGRAPHY,
      elevation: isDark ? ELEVATION.dark : ELEVATION.light,
      platform: PLATFORM_TOKENS,
      motion: MOTION_TOKENS,
      zIndex: Z_INDEX,
      reducedMotion,
      setPreference,
    };
  }, [mode, preference, reducedMotion, setPreference]);

  return React.createElement(ThemeContext.Provider, { value }, children);
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    throw new Error("useTheme must be used within a ThemeProvider");
  }
  return ctx;
}

export function useReducedMotion(): boolean {
  const ctx = useContext(ThemeContext);
  const fallbackReducedMotion = useSystemReducedMotion(ctx === null);
  return ctx ? ctx.reducedMotion : fallbackReducedMotion;
}
