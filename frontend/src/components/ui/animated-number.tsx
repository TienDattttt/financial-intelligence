"use client";

import * as React from "react";
import NumberFlow, { useIsSupported } from "@number-flow/react";
import { usePrefersReducedMotion } from "@/lib/echarts-theme";
import { formatNumber, MINUS_SIGN } from "@/lib/format";
import { cn } from "@/lib/utils";

const subscribeNoop = () => () => {};

const ROLLING_TIMING: EffectTiming = {
  duration: 320,
  easing: "cubic-bezier(0.22, 1, 0.36, 1)",
};

const OPACITY_TIMING: EffectTiming = {
  duration: 200,
  easing: "cubic-bezier(0.22, 1, 0.36, 1)",
};

export interface AnimatedNumberProps {
  /** Raw numeric value to display. */
  value: number | null | undefined;
  /** Number of decimal digits (vi-VN locale). */
  decimals?: number;
  /** Optional prefix (e.g., "+"). */
  prefix?: string;
  /** Optional suffix (e.g., "%", " tỷ đồng", "x"). */
  suffix?: string;
  /** Fallback text when value is null/NaN. */
  fallback?: string;
  /**
   * When true, plays a single 650ms semantic tint highlight behind the digits
   * whenever the value updates due to user interaction (e.g. Stress Test shock or period change).
   */
  flashOnChange?: boolean;
  /**
   * When true (e.g. distress count or debt-at-risk), an increase flashes red
   * (`flash-down`) and a decrease flashes green (`flash-up`).
   */
  higherIsWorse?: boolean;
  className?: string;
}

/**
 * Institutional rolling-digit numeric readout backed by `@number-flow/react` (~6 KB).
 * Enforces `vi-VN` locale, `tabular-nums`, true Unicode minus sign (`−` U+2212),
 * hydration safety, and automatic `prefers-reduced-motion` fallback.
 */
export const AnimatedNumber = React.memo(function AnimatedNumber({
  value,
  decimals = 0,
  prefix = "",
  suffix = "",
  fallback = "-",
  flashOnChange = false,
  higherIsWorse = false,
  className,
}: AnimatedNumberProps) {
  const hydrated = React.useSyncExternalStore(
    subscribeNoop,
    () => true,
    () => false,
  );
  const isSupported = useIsSupported();
  const reducedMotion = usePrefersReducedMotion();
  const canAnimate = isSupported && !reducedMotion;

  const prevValueRef = React.useRef<number | null>(null);
  const [flashState, setFlashState] = React.useState<{
    dir: "up" | "down";
    seq: number;
  } | null>(null);

  const isFiniteVal = typeof value === "number" && Number.isFinite(value);

  React.useEffect(() => {
    if (!isFiniteVal) {
      prevValueRef.current = null;
      return;
    }
    const prev = prevValueRef.current;
    prevValueRef.current = value;

    if (!flashOnChange || prev === null || Math.abs(value - prev) < 1e-9) {
      return;
    }
    const isHigher = value > prev;
    const isGood = higherIsWorse ? !isHigher : isHigher;
    setFlashState((cur) => ({
      dir: isGood ? "up" : "down",
      seq: (cur?.seq ?? 0) + 1,
    }));
  }, [flashOnChange, higherIsWorse, isFiniteVal, value]);

  if (!isFiniteVal) {
    return <span className={cn("num", className)}>{fallback}</span>;
  }

  const threshold = 0.5 * Math.pow(10, -decimals);
  const clean = Math.abs(value) < threshold ? 0 : value;
  const isNegative = clean < 0;
  const absVal = Math.abs(clean);
  const effectivePrefix = isNegative ? `${MINUS_SIGN}${prefix}` : prefix;

  const isJsdom =
    typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent);
  const useRolling = hydrated && canAnimate && !isJsdom;

  const flashOverlay =
    flashOnChange && flashState ? (
      <span
        key={flashState.seq}
        aria-hidden="true"
        className={cn(
          "pointer-events-none absolute -inset-x-1 inset-y-0 rounded-sm",
          flashState.dir === "up" ? "flash-up" : "flash-down",
        )}
      />
    ) : null;

  if (!useRolling) {
    const formatted =
      clean === 0 && decimals === 0
        ? "0"
        : formatNumber(absVal, decimals);
    return (
      <span className={cn("num relative inline-flex items-baseline", className)}>
        {flashOverlay}
        <span className="relative">
          {effectivePrefix}
          {formatted}
          {suffix}
        </span>
      </span>
    );
  }

  return (
    <span className={cn("num relative inline-flex items-baseline", className)}>
      {flashOverlay}
      <NumberFlow
        className="relative"
        value={absVal}
        locales="vi-VN"
        prefix={effectivePrefix || undefined}
        suffix={suffix || undefined}
        format={{
          minimumFractionDigits: decimals,
          maximumFractionDigits: decimals,
        }}
        transformTiming={ROLLING_TIMING}
        spinTiming={ROLLING_TIMING}
        opacityTiming={OPACITY_TIMING}
        respectMotionPreference
      />
    </span>
  );
});
