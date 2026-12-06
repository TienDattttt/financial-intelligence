// AUTO-GENERATED FILE — DO NOT EDIT DIRECTLY.
// Source: mobile-ui-handoff/tokens/tokens.json
// Regenerate via: npm --prefix mobile run sync-tokens

export type ResolvedThemeMode = "light" | "dark";
export type ThemePreference = "light" | "dark" | "system";

export const TOKENS_METADATA = {
  "system": "FinIntel Continuity Mobile",
  "version": "1.0.0",
  "status": "Figma Handoff Baseline"
} as const;

export interface SemanticColorTokens {
  readonly surface: {
    readonly canvas: string;
    readonly surface: string;
    readonly surfaceMuted: string;
    readonly surfaceHover: string;
    readonly scrim: string;
    readonly sheetHandle: string;
  };
  readonly border: {
    readonly default: string;
    readonly strong: string;
    readonly chartSplitLine: string;
  };
  readonly ink: {
    readonly primary: string;
    readonly muted: string;
    readonly subtle: string;
  };
  readonly brand: {
    readonly primary: string;
    readonly primaryHover: string;
    readonly primaryForeground: string;
    readonly accentInk: string;
    readonly accentHover: string;
    readonly accentSoft: string;
  };
  readonly state: {
    readonly disabledBg: string;
    readonly disabledFg: string;
  };
  readonly market: {
    readonly up: string;
    readonly down: string;
    readonly unchanged: string;
  };
  readonly risk: {
    readonly low: string;
    readonly lowSoft: string;
    readonly mid: string;
    readonly midSoft: string;
    readonly high: string;
    readonly highSoft: string;
    readonly neutralFlag: string;
  };
  readonly quintile: {
    readonly q1: string;
    readonly q2: string;
    readonly q3: string;
    readonly q4: string;
    readonly q5: string;
  };
}

export const LIGHT_COLORS: SemanticColorTokens = {
  "surface": {
    "canvas": "#f8fafc",
    "surface": "#ffffff",
    "surfaceMuted": "#f1f5f9",
    "surfaceHover": "#e9eff6",
    "scrim": "rgba(15, 23, 42, 0.48)",
    "sheetHandle": "#cbd5e1"
  },
  "border": {
    "default": "#e2e8f0",
    "strong": "#cbd5e1",
    "chartSplitLine": "#e2e8f0"
  },
  "ink": {
    "primary": "#0f172a",
    "muted": "#475569",
    "subtle": "#5b6b82"
  },
  "brand": {
    "primary": "#163a5f",
    "primaryHover": "#0f2a47",
    "primaryForeground": "#ffffff",
    "accentInk": "#163a5f",
    "accentHover": "#0f2a47",
    "accentSoft": "#e8eff7"
  },
  "state": {
    "disabledBg": "#e2e8f0",
    "disabledFg": "#64748b"
  },
  "market": {
    "up": "#0d7a42",
    "down": "#c7362f",
    "unchanged": "#9a6e00"
  },
  "risk": {
    "low": "#166534",
    "lowSoft": "#eaf7ef",
    "mid": "#92400e",
    "midSoft": "#fef3dc",
    "high": "#991b1b",
    "highSoft": "#fdecec",
    "neutralFlag": "#475569"
  },
  "quintile": {
    "q1": "#991b1b",
    "q2": "#c96b18",
    "q3": "#64748b",
    "q4": "#3b8765",
    "q5": "#166534"
  }
} as const;

export const DARK_COLORS: SemanticColorTokens = {
  "surface": {
    "canvas": "#0b0f14",
    "surface": "#11161f",
    "surfaceMuted": "#171e2b",
    "surfaceHover": "#1e293b",
    "scrim": "rgba(2, 6, 12, 0.72)",
    "sheetHandle": "#334155"
  },
  "border": {
    "default": "#222b3a",
    "strong": "#334155",
    "chartSplitLine": "#1e293b"
  },
  "ink": {
    "primary": "#f1f5f9",
    "muted": "#94a3b8",
    "subtle": "#8b9bb2"
  },
  "brand": {
    "primary": "#1d4ed8",
    "primaryHover": "#2563eb",
    "primaryForeground": "#ffffff",
    "accentInk": "#60a5fa",
    "accentHover": "#93c5fd",
    "accentSoft": "#17253b"
  },
  "state": {
    "disabledBg": "#1e293b",
    "disabledFg": "#64748b"
  },
  "market": {
    "up": "#34d399",
    "down": "#f87171",
    "unchanged": "#fbbf24"
  },
  "risk": {
    "low": "#34d399",
    "lowSoft": "#0d2b22",
    "mid": "#fbbf24",
    "midSoft": "#2e210a",
    "high": "#f87171",
    "highSoft": "#381418",
    "neutralFlag": "#94a3b8"
  },
  "quintile": {
    "q1": "#f87171",
    "q2": "#fb923c",
    "q3": "#94a3b8",
    "q4": "#6ee7b7",
    "q5": "#34d399"
  }
} as const;

export const SPACING = {
  "0": 0,
  "1": 4,
  "2": 8,
  "3": 12,
  "4": 16,
  "5": 20,
  "6": 24,
  "8": 32,
  "1_5": 6,
  "2_5": 10,
  "3_5": 14,
  "semantic": {
    "gutterCompact375": 12,
    "gutterStandard390": 14,
    "cardPadding": 12,
    "cardPaddingRelaxed": 16,
    "sectionGap": 12,
    "touchTargetGap": 8
  }
} as const;
export type SpacingTokens = typeof SPACING;

export const RADIUS = {
  "sm": 4,
  "md": 6,
  "lg": 8,
  "xl": 12,
  "sheetTop": 18,
  "pill": 9999
} as const;
export type RadiusTokens = typeof RADIUS;

export const ELEVATION = {
  "light": {
    "flat": "none",
    "xs": "0 1px 2px 0 rgba(15, 23, 42, 0.05)",
    "popover": "0 4px 16px 0 rgba(15, 23, 42, 0.10)",
    "sheet": "0 -8px 28px 0 rgba(15, 23, 42, 0.16)"
  },
  "dark": {
    "flat": "none",
    "xs": "0 1px 2px 0 rgba(0, 0, 0, 0.35)",
    "popover": "0 8px 24px 0 rgba(0, 0, 0, 0.50)",
    "sheet": "0 -10px 32px 0 rgba(0, 0, 0, 0.56)"
  }
} as const;
export type ElevationTokens = typeof ELEVATION;

export const TYPOGRAPHY = {
  "fontFamily": {
    "sans": [
      "IBM Plex Sans",
      "system-ui",
      "-apple-system",
      "Roboto",
      "sans-serif"
    ],
    "mono": [
      "IBM Plex Mono",
      "ui-monospace",
      "SFMono-Regular",
      "Menlo",
      "monospace"
    ],
    "sansPrimary": "IBM Plex Sans",
    "monoPrimary": "IBM Plex Mono"
  },
  "scale": {
    "displayKpi": {
      "fontFamily": "IBM Plex Mono",
      "fontSize": 26,
      "lineHeight": 32,
      "fontWeight": "700",
      "letterSpacing": -0.52
    },
    "screenTitle": {
      "fontFamily": "IBM Plex Sans",
      "fontSize": 18,
      "lineHeight": 24,
      "fontWeight": "700",
      "letterSpacing": -0.27
    },
    "sectionTitle": {
      "fontFamily": "IBM Plex Sans",
      "fontSize": 14,
      "lineHeight": 20,
      "fontWeight": "600",
      "letterSpacing": -0.14
    },
    "cardTitle": {
      "fontFamily": "IBM Plex Sans",
      "fontSize": 13,
      "lineHeight": 18,
      "fontWeight": "600",
      "letterSpacing": 0
    },
    "body": {
      "fontFamily": "IBM Plex Sans",
      "fontSize": 14,
      "lineHeight": 21,
      "fontWeight": "400",
      "letterSpacing": 0
    },
    "bodyCompact": {
      "fontFamily": "IBM Plex Sans",
      "fontSize": 12.5,
      "lineHeight": 18,
      "fontWeight": "400",
      "letterSpacing": 0
    },
    "label": {
      "fontFamily": "IBM Plex Sans",
      "fontSize": 12,
      "lineHeight": 16,
      "fontWeight": "600",
      "letterSpacing": 0
    },
    "caption": {
      "fontFamily": "IBM Plex Sans",
      "fontSize": 11,
      "lineHeight": 15,
      "fontWeight": "500",
      "letterSpacing": 0.06
    },
    "tabLabel": {
      "fontFamily": "IBM Plex Sans",
      "fontSize": 10.5,
      "lineHeight": 13,
      "fontWeight": "600",
      "letterSpacing": 0.11
    },
    "monoKpi": {
      "fontFamily": "IBM Plex Mono",
      "fontSize": 18,
      "lineHeight": 22,
      "fontWeight": "700",
      "letterSpacing": -0.27
    },
    "monoCell": {
      "fontFamily": "IBM Plex Mono",
      "fontSize": 12,
      "lineHeight": 16,
      "fontWeight": "500",
      "letterSpacing": 0
    },
    "monoBadge": {
      "fontFamily": "IBM Plex Mono",
      "fontSize": 11,
      "lineHeight": 14,
      "fontWeight": "700",
      "letterSpacing": 0.22
    }
  },
  "numericRules": {
    "fontVariantNumeric": [
      "tabular-nums",
      "lining-nums"
    ],
    "locale": "vi-VN",
    "decimalSeparator": ",",
    "thousandsSeparator": ".",
    "dynamicType": {
      "bodyMaxScale": 2,
      "chromeMaxScale": 1.35,
      "tableCellMaxScale": 1.35,
      "tabularMinWidthPx": 72
    }
  }
} as const;
export type TypographyTokens = typeof TYPOGRAPHY;

export const PLATFORM_TOKENS = {
  "touchTarget": {
    "iosMin": 44,
    "androidMin": 48,
    "denseChipMinHeight": 32
  },
  "chrome": {
    "topBarHeight": 48,
    "tabBarHeight": 58,
    "iosStatusBar": 44,
    "iosDynamicIsland": 54,
    "iosHomeIndicator": 34,
    "androidStatusBar": 28,
    "androidGestureNav": 20
  },
  "sheetDetents": {
    "peek": 0.36,
    "half": 0.58,
    "full": 0.92
  },
  "breakpoints": {
    "compactPhone": 375,
    "standardPhone": 390,
    "largePhone": 430
  }
} as const;
export type PlatformTokens = typeof PLATFORM_TOKENS;

export const MOTION_TOKENS = {
  "easing": {
    "expoOut": [
      0.22,
      1,
      0.36,
      1
    ],
    "standard": [
      0.2,
      0,
      0,
      1
    ],
    "exitAccelerate": [
      0.4,
      0,
      1,
      1
    ]
  },
  "duration": {
    "press": 120,
    "routine": 180,
    "sheetExit": 180,
    "pushExit": 220,
    "sheetEnter": 260,
    "pushEnter": 280,
    "flashDelta": 650,
    "skeletonShimmer": 1500
  },
  "haptics": {
    "tabSwitch": "Selection",
    "filterToggle": "Light Impact",
    "primaryAction": "Medium Impact",
    "destructiveWarning": "Notification Warning",
    "dataSaved": "Notification Success",
    "validationError": "Notification Error"
  },
  "reducedMotion": {
    "preserveOpacityColorFlash": true,
    "disableSpatialSlide": true,
    "disableShimmerSweep": true,
    "fallbackDurationMs": 0.01
  }
} as const;
export type MotionTokens = typeof MOTION_TOKENS;

export const Z_INDEX = {
  "base": 0,
  "stickySubHeader": 20,
  "pinnedColumn": 25,
  "topBar": 30,
  "tabBar": 40,
  "floatingCompareBar": 45,
  "scrim": 60,
  "bottomSheet": 70,
  "modal": 80,
  "toast": 90
} as const;
export type ZIndexTokens = typeof Z_INDEX;
