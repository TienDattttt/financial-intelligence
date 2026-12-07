import * as React from "react";
import type { EChartsOption } from "echarts";

export type ResolvedTheme = "light" | "dark";
export type ThemePreference = "light" | "dark" | "system";

export const THEME_STORAGE_KEY = "finintel:theme:v1";

const chartViFormatterCache = new Map<string, Intl.NumberFormat>();

function getChartViFormatter(
  decimals: number,
  trimTrailingZeros: boolean,
): Intl.NumberFormat {
  const key = `${decimals}|${trimTrailingZeros ? 1 : 0}`;
  let formatter = chartViFormatterCache.get(key);
  if (!formatter) {
    formatter = new Intl.NumberFormat("vi-VN", {
      minimumFractionDigits: trimTrailingZeros ? 0 : decimals,
      maximumFractionDigits: decimals,
    });
    chartViFormatterCache.set(key, formatter);
  }
  return formatter;
}

/**
 * Shared Vietnamese locale number formatter for ECharts axes & tooltips
 * (e.g., 1234.5 -> "1.234,5"). Avoids mixing "." and "," decimal separators.
 */
export function formatChartNumber(
  value: number,
  decimals = 1,
  options?: { trimTrailingZeros?: boolean },
): string {
  if (!Number.isFinite(value)) return "-";
  return getChartViFormatter(decimals, Boolean(options?.trimTrailingZeros)).format(value);
}

export function formatChartPercent(
  value: number,
  decimals = 1,
  options?: { isRatio?: boolean; signed?: boolean },
): string {
  if (!Number.isFinite(value)) return "-";
  const pct = options?.isRatio ? value * 100 : value;
  const absFormatted = formatChartNumber(Math.abs(pct), decimals);
  if (pct < 0) return `−${absFormatted}%`;
  if (pct > 0 && options?.signed) return `+${absFormatted}%`;
  return `${absFormatted}%`;
}

/**
 * Escapes &, <, >, ", and ' before interpolating dynamic strings into ECharts HTML tooltips
 * (where TooltipHTMLContent assigns formatter strings to innerHTML).
 */
export function escapeTooltipHtml(
  value: string | number | null | undefined,
): string {
  if (value === null || value === undefined) return "";
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export interface ChartPalette {
  theme: ResolvedTheme;
  fontFamily: string;
  monoFontFamily: string;
  surface: string;
  surfaceMuted: string;
  canvas: string;
  border: string;
  borderStrong: string;
  splitLine: string;
  ink: string;
  inkMuted: string;
  inkSubtle: string;
  tooltipBg: string;
  tooltipBorder: string;
  tooltipText: string;
  company: string;
  companyAreaTop: string;
  companyAreaBottom: string;
  peerMedian: string;
  peerMedianMuted: string;
  peerBandFill: string;
  fallbackAreaFill: string;
  riskLow: string;
  riskMid: string;
  riskHigh: string;
  riskHighMuted: string;
  riskHighBandFill: string;
  riskHighBandBorder: string;
  neutral: string;
  waterfall: {
    base: string;
    increase: string;
    decrease: string;
    other: string;
    final: string;
  };
  /** Institutional 5-series palette — strictly NO purple/violet (#6B4C9A) or cyan. */
  series: readonly [string, string, string, string, string];
}

export const LIGHT_CHART_PALETTE: ChartPalette = {
  theme: "light",
  fontFamily: '"IBM Plex Sans", system-ui, -apple-system, sans-serif',
  monoFontFamily: '"IBM Plex Mono", ui-monospace, SFMono-Regular, monospace',
  surface: "#FFFFFF",
  surfaceMuted: "#F1F5F9",
  canvas: "#F8FAFC",
  border: "#E2E8F0",
  borderStrong: "#CBD5E1",
  splitLine: "#E2E8F0",
  ink: "#0F172A",
  inkMuted: "#475569",
  inkSubtle: "#5B6B82",
  tooltipBg: "#FFFFFF",
  tooltipBorder: "#CBD5E1",
  tooltipText: "#0F172A",
  company: "#163A5F",
  companyAreaTop: "rgba(22, 58, 95, 0.16)",
  companyAreaBottom: "rgba(22, 58, 95, 0.01)",
  peerMedian: "#475569",
  peerMedianMuted: "rgba(71, 85, 105, 0.28)",
  peerBandFill: "rgba(71, 85, 105, 0.14)",
  fallbackAreaFill: "rgba(146, 64, 14, 0.10)",
  riskLow: "#166534",
  riskMid: "#92400E",
  riskHigh: "#991B1B",
  riskHighMuted: "rgba(153, 27, 27, 0.28)",
  riskHighBandFill: "rgba(153, 27, 27, 0.12)",
  riskHighBandBorder: "rgba(153, 27, 27, 0.28)",
  neutral: "#5B6B82",
  waterfall: {
    base: "#475569",
    increase: "#991B1B",
    decrease: "#166534",
    other: "#5B6B82",
    final: "#163A5F",
  },
  series: ["#163A5F", "#166534", "#92400E", "#991B1B", "#C2410C"],
};

export const DARK_CHART_PALETTE: ChartPalette = {
  theme: "dark",
  fontFamily: '"IBM Plex Sans", system-ui, -apple-system, sans-serif',
  monoFontFamily: '"IBM Plex Mono", ui-monospace, SFMono-Regular, monospace',
  surface: "#11161F",
  surfaceMuted: "#171E2B",
  canvas: "#0B0F14",
  border: "#222B3A",
  borderStrong: "#334155",
  splitLine: "#1E293B",
  ink: "#F1F5F9",
  inkMuted: "#94A3B8",
  inkSubtle: "#8B9BB2",
  tooltipBg: "#11161F",
  tooltipBorder: "#334155",
  tooltipText: "#F1F5F9",
  company: "#60A5FA",
  companyAreaTop: "rgba(96, 165, 250, 0.22)",
  companyAreaBottom: "rgba(96, 165, 250, 0.02)",
  peerMedian: "#94A3B8",
  peerMedianMuted: "rgba(148, 163, 184, 0.28)",
  peerBandFill: "rgba(148, 163, 184, 0.16)",
  fallbackAreaFill: "rgba(251, 191, 36, 0.12)",
  riskLow: "#34D399",
  riskMid: "#FBBF24",
  riskHigh: "#F87171",
  riskHighMuted: "rgba(248, 113, 113, 0.28)",
  riskHighBandFill: "rgba(248, 113, 113, 0.18)",
  riskHighBandBorder: "rgba(248, 113, 113, 0.36)",
  neutral: "#94A3B8",
  waterfall: {
    base: "#94A3B8",
    increase: "#F87171",
    decrease: "#34D399",
    other: "#8B9BB2",
    final: "#60A5FA",
  },
  series: ["#60A5FA", "#34D399", "#FBBF24", "#F87171", "#FB923C"],
};

function readCssToken(
  styles: CSSStyleDeclaration | null,
  varName: string,
  fallback: string,
): string {
  if (!styles) return fallback;
  const val = styles.getPropertyValue(varName).trim();
  return val || fallback;
}

const cachedClientPalettes = new Map<ResolvedTheme, ChartPalette>();
let activeDocThemeObserver: MutationObserver | null = null;

function invalidatePaletteCache(): void {
  cachedClientPalettes.clear();
}

export function getChartPalette(theme: ResolvedTheme): ChartPalette {
  const base = theme === "dark" ? DARK_CHART_PALETTE : LIGHT_CHART_PALETTE;
  if (typeof window === "undefined" || typeof document === "undefined") {
    return base;
  }

  // Only read from cache when the singleton MutationObserver is actively tracking DOM token updates.
  if (activeDocThemeObserver) {
    const cached = cachedClientPalettes.get(theme);
    if (cached) return cached;
  }

  const styles = window.getComputedStyle(document.documentElement);
  const surface = readCssToken(styles, "--surface", base.surface);
  const surfaceMuted = readCssToken(styles, "--surface-muted", base.surfaceMuted);
  const canvas = readCssToken(styles, "--canvas", base.canvas);
  const border = readCssToken(styles, "--border-color", base.border);
  const borderStrong = readCssToken(styles, "--border-strong-color", base.borderStrong);
  const splitLine = readCssToken(styles, "--chart-split-line", base.splitLine);
  const ink = readCssToken(styles, "--ink", base.ink);
  const inkMuted = readCssToken(styles, "--ink-muted", base.inkMuted);
  const inkSubtle = readCssToken(styles, "--ink-subtle", base.inkSubtle);
  const company = readCssToken(styles, "--accent-ink", base.company);
  const riskLow = readCssToken(styles, "--risk-low", base.riskLow);
  const riskMid = readCssToken(styles, "--risk-mid", base.riskMid);
  const riskHigh = readCssToken(styles, "--risk-high", base.riskHigh);

  const resolved: ChartPalette = {
    ...base,
    surface,
    surfaceMuted,
    canvas,
    border,
    borderStrong,
    splitLine,
    ink,
    inkMuted,
    inkSubtle,
    tooltipBg: surface,
    tooltipBorder: borderStrong,
    tooltipText: ink,
    company,
    peerMedian: inkMuted,
    riskLow,
    riskMid,
    riskHigh,
    neutral: inkSubtle,
    waterfall: {
      base: inkMuted,
      increase: riskHigh,
      decrease: riskLow,
      other: inkSubtle,
      final: company,
    },
    series: [company, riskLow, riskMid, riskHigh, base.series[4]],
  };

  if (activeDocThemeObserver) {
    cachedClientPalettes.set(theme, resolved);
  }
  return resolved;
}

export function resolveThemePreference(
  preference: ThemePreference,
  systemPrefersDark: boolean,
): ResolvedTheme {
  if (preference === "dark") return "dark";
  if (preference === "light") return "light";
  return systemPrefersDark ? "dark" : "light";
}

export function getChartMotionOptions(reducedMotion: boolean): Pick<
  EChartsOption,
  "animation" | "animationDuration" | "animationDurationUpdate" | "animationEasing"
> {
  if (reducedMotion) {
    return {
      animation: false,
      animationDuration: 0,
      animationDurationUpdate: 0,
    };
  }
  return {
    animation: true,
    animationDuration: 250,
    animationDurationUpdate: 250,
    animationEasing: "cubicOut",
  };
}

function mergeAxisDefaults(
  axis: unknown,
  palette: ChartPalette,
): unknown {
  if (!axis) return axis;
  const applySingle = (ax: Record<string, unknown>) => {
    const axisLine = (ax.axisLine as Record<string, unknown> | undefined) ?? {};
    const axisLineStyle = (axisLine.lineStyle as Record<string, unknown> | undefined) ?? {};
    const axisLabel = (ax.axisLabel as Record<string, unknown> | undefined) ?? {};
    const nameTextStyle = (ax.nameTextStyle as Record<string, unknown> | undefined) ?? {};
    const splitLine = (ax.splitLine as Record<string, unknown> | undefined) ?? {};
    const splitLineStyle = (splitLine.lineStyle as Record<string, unknown> | undefined) ?? {};

    return {
      ...ax,
      axisLine: {
        ...axisLine,
        lineStyle: { color: palette.border, ...axisLineStyle },
      },
      axisLabel: {
        color: palette.inkMuted,
        fontSize: 11,
        fontFamily: palette.fontFamily,
        ...axisLabel,
      },
      nameTextStyle: {
        color: palette.inkMuted,
        fontSize: 11,
        fontFamily: palette.fontFamily,
        ...nameTextStyle,
      },
      splitLine: {
        ...splitLine,
        lineStyle: { color: palette.splitLine, ...splitLineStyle },
      },
    };
  };

  if (Array.isArray(axis)) {
    return axis.map((item) =>
      item && typeof item === "object" ? applySingle(item as Record<string, unknown>) : item,
    );
  }
  if (typeof axis === "object") {
    return applySingle(axis as Record<string, unknown>);
  }
  return axis;
}

export function applyChartThemeDefaults(
  option: EChartsOption,
  theme: ResolvedTheme,
  reducedMotion: boolean,
): EChartsOption {
  const palette = getChartPalette(theme);
  const motion = getChartMotionOptions(reducedMotion);
  const opt = option as Record<string, unknown>;

  const tooltip = opt.tooltip as Record<string, unknown> | undefined;
  const tooltipTextStyle = (tooltip?.textStyle as Record<string, unknown> | undefined) ?? {};
  const tooltipAxisPointer = (tooltip?.axisPointer as Record<string, unknown> | undefined) ?? undefined;

  const legend = opt.legend as Record<string, unknown> | undefined;
  const legendTextStyle = (legend?.textStyle as Record<string, unknown> | undefined) ?? {};

  const existingTextStyle = (opt.textStyle as Record<string, unknown> | undefined) ?? {};

  return {
    ...option,
    backgroundColor: "transparent",
    color: [...palette.series],
    textStyle: {
      fontFamily: palette.fontFamily,
      color: palette.ink,
      ...existingTextStyle,
    },
    ...motion,
    ...(tooltip
      ? {
          tooltip: {
            confine: true,
            transitionDuration: 0,
            backgroundColor: palette.tooltipBg,
            borderColor: palette.tooltipBorder,
            borderWidth: 1,
            extraCssText:
              theme === "dark"
                ? "box-shadow: 0 8px 24px rgba(0, 0, 0, 0.50); border-radius: 6px;"
                : "box-shadow: 0 4px 16px rgba(15, 23, 42, 0.10); border-radius: 6px;",
            ...tooltip,
            ...(tooltipAxisPointer
              ? {
                  axisPointer: {
                    animation: false,
                    ...tooltipAxisPointer,
                  },
                }
              : {}),
            textStyle: {
              color: palette.tooltipText,
              fontFamily: palette.fontFamily,
              fontSize: 12,
              ...tooltipTextStyle,
            },
          },
        }
      : {}),
    ...(legend
      ? {
          legend: {
            ...legend,
            textStyle: {
              color: palette.inkMuted,
              fontFamily: palette.fontFamily,
              fontSize: 11,
              ...legendTextStyle,
            },
          },
        }
      : {}),
    ...(opt.xAxis ? { xAxis: mergeAxisDefaults(opt.xAxis, palette) as EChartsOption["xAxis"] } : {}),
    ...(opt.yAxis ? { yAxis: mergeAxisDefaults(opt.yAxis, palette) as EChartsOption["yAxis"] } : {}),
  };
}

// --- Singleton external stores (1 MutationObserver + 1 matchMedia shared across all charts) ---
const docThemeListeners = new Set<() => void>();
let docThemeVersion = 0;

function readDocumentThemeNow(): ResolvedTheme {
  if (typeof document === "undefined") return "light";
  return document.documentElement.classList.contains("dark") ? "dark" : "light";
}

function subscribeDocumentTheme(listener: () => void): () => void {
  docThemeListeners.add(listener);
  if (
    typeof document !== "undefined" &&
    typeof MutationObserver !== "undefined" &&
    !activeDocThemeObserver
  ) {
    activeDocThemeObserver = new MutationObserver(() => {
      invalidatePaletteCache();
      docThemeVersion += 1;
      for (const fn of docThemeListeners) fn();
    });
    activeDocThemeObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["class", "data-theme", "style"],
    });
  }
  return () => {
    docThemeListeners.delete(listener);
    if (docThemeListeners.size === 0 && activeDocThemeObserver) {
      activeDocThemeObserver.disconnect();
      activeDocThemeObserver = null;
      invalidatePaletteCache();
    }
  };
}

function getDocumentThemeVersionSnapshot(): number {
  return docThemeVersion;
}

function getDocumentThemeVersionServerSnapshot(): number {
  return 0;
}

const reducedMotionListeners = new Set<() => void>();
let activeReducedMotionMq: MediaQueryList | null = null;
let activeReducedMotionHandler: (() => void) | null = null;

function subscribeReducedMotion(listener: () => void): () => void {
  reducedMotionListeners.add(listener);
  if (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    !activeReducedMotionMq
  ) {
    activeReducedMotionMq = window.matchMedia("(prefers-reduced-motion: reduce)");
    activeReducedMotionHandler = () => {
      for (const fn of reducedMotionListeners) fn();
    };
    activeReducedMotionMq.addEventListener("change", activeReducedMotionHandler);
  }
  return () => {
    reducedMotionListeners.delete(listener);
    if (
      reducedMotionListeners.size === 0 &&
      activeReducedMotionMq &&
      activeReducedMotionHandler
    ) {
      activeReducedMotionMq.removeEventListener("change", activeReducedMotionHandler);
      activeReducedMotionMq = null;
      activeReducedMotionHandler = null;
    }
  };
}

function readReducedMotionNow(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

const subscribeNoop = () => () => {};

export function usePrefersReducedMotion(): boolean {
  // Server & initial hydration pass return false to prevent hydration mismatches.
  return React.useSyncExternalStore(
    subscribeReducedMotion,
    readReducedMotionNow,
    () => false,
  );
}

export function useResolvedDocumentTheme(): ResolvedTheme {
  // Server & initial hydration pass return "light" to prevent hydration mismatches.
  return React.useSyncExternalStore(
    subscribeDocumentTheme,
    readDocumentThemeNow,
    () => "light",
  );
}

export function useChartTheme(): {
  theme: ResolvedTheme;
  palette: ChartPalette;
  reducedMotion: boolean;
} {
  const theme = useResolvedDocumentTheme();
  const reducedMotion = usePrefersReducedMotion();
  const tokenVersion = React.useSyncExternalStore(
    subscribeDocumentTheme,
    getDocumentThemeVersionSnapshot,
    getDocumentThemeVersionServerSnapshot,
  );
  // useSyncExternalStore returns false on SSR and during the React hydration
  // pass, then true on the client — preventing inline-style hydration
  // mismatches from getComputedStyle() in dark mode or hex-case differences.
  const hydrated = React.useSyncExternalStore(
    subscribeNoop,
    () => true,
    () => false,
  );

  const palette = React.useMemo(() => {
    void tokenVersion;
    return hydrated ? getChartPalette(theme) : LIGHT_CHART_PALETTE;
  }, [hydrated, theme, tokenVersion]);
  return { theme, palette, reducedMotion };
}
