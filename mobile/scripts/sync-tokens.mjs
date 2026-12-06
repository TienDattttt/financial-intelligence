#!/usr/bin/env node
/**
 * Compiles `../mobile-ui-handoff/tokens/tokens.json` into `mobile/src/theme/tokens.generated.ts`.
 * Supports `--check` for CI drift verification (exit 1 on drift or missing target).
 * NEVER invoked inside EAS build hooks.
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const MOBILE_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(MOBILE_ROOT, "..");
const SOURCE_TOKENS_PATH = path.join(REPO_ROOT, "mobile-ui-handoff", "tokens", "tokens.json");
const TARGET_TS_PATH = path.join(MOBILE_ROOT, "src", "theme", "tokens.generated.ts");

function parsePx(raw, label) {
  if (typeof raw === "number") return raw;
  if (typeof raw === "string" && raw.endsWith("px")) {
    const n = Number.parseFloat(raw.slice(0, -2));
    if (Number.isFinite(n)) return n;
  }
  throw new Error(`Invalid pixel dimension for ${label}: ${String(raw)}`);
}

function parseMs(raw, label) {
  if (typeof raw === "number") return raw;
  if (typeof raw === "string" && raw.endsWith("ms")) {
    const n = Number.parseFloat(raw.slice(0, -2));
    if (Number.isFinite(n)) return n;
  }
  throw new Error(`Invalid millisecond duration for ${label}: ${String(raw)}`);
}

function parseEmToPx(raw, fontSizePx, label) {
  if (typeof raw === "number") return raw;
  if (typeof raw === "string" && raw.endsWith("em")) {
    const em = Number.parseFloat(raw.slice(0, -2));
    if (Number.isFinite(em)) {
      const scaled = Math.round(em * fontSizePx * 100) / 100;
      return Object.is(scaled, -0) ? 0 : scaled;
    }
  }
  throw new Error(`Invalid em value for ${label}: ${String(raw)}`);
}

function extractPalette(colorGroup) {
  const result = {};
  for (const [groupName, groupValues] of Object.entries(colorGroup)) {
    const groupOut = {};
    for (const [tokenName, tokenObj] of Object.entries(groupValues)) {
      groupOut[tokenName] = tokenObj.$value;
    }
    result[groupName] = groupOut;
  }
  return result;
}

function extractTypography(typo) {
  const sansStack = typo.fontFamily.sans.$value;
  const monoStack = typo.fontFamily.mono.$value;

  const resolveFamily = (ref) => {
    if (ref === "{typography.fontFamily.sans}") return sansStack[0];
    if (ref === "{typography.fontFamily.mono}") return monoStack[0];
    return String(ref);
  };

  const scale = {};
  for (const [key, entry] of Object.entries(typo.scale)) {
    const v = entry.$value;
    const fontSize = parsePx(v.fontSize, `typography.scale.${key}.fontSize`);
    const lineHeight = parsePx(v.lineHeight, `typography.scale.${key}.lineHeight`);
    const letterSpacing = parseEmToPx(
      v.letterSpacing,
      fontSize,
      `typography.scale.${key}.letterSpacing`,
    );
    scale[key] = {
      fontFamily: resolveFamily(v.fontFamily),
      fontSize,
      lineHeight,
      fontWeight: String(v.fontWeight),
      letterSpacing,
    };
  }

  return {
    fontFamily: {
      sans: sansStack,
      mono: monoStack,
      sansPrimary: sansStack[0],
      monoPrimary: monoStack[0],
    },
    scale,
    numericRules: {
      fontVariantNumeric: ["tabular-nums", "lining-nums"],
      locale: typo.numericRules.locale,
      decimalSeparator: typo.numericRules.decimalSeparator,
      thousandsSeparator: typo.numericRules.thousandsSeparator,
      dynamicType: {
        bodyMaxScale: typo.numericRules.dynamicType.bodyMaxScale,
        chromeMaxScale: typo.numericRules.dynamicType.chromeMaxScale,
        tableCellMaxScale: typo.numericRules.dynamicType.tableCellMaxScale,
        tabularMinWidthPx: typo.numericRules.dynamicType.tabularMinWidthPx,
      },
    },
  };
}

function extractSpacing(spacingRaw) {
  const out = {};
  for (const [key, entry] of Object.entries(spacingRaw)) {
    if (key === "semantic") {
      const semantic = {};
      for (const [sKey, sEntry] of Object.entries(entry)) {
        semantic[sKey] = parsePx(sEntry.$value, `spacing.semantic.${sKey}`);
      }
      out.semantic = semantic;
    } else {
      out[key] = parsePx(entry.$value, `spacing.${key}`);
    }
  }
  return out;
}

function extractRadius(radiusRaw) {
  const out = {};
  for (const [key, entry] of Object.entries(radiusRaw)) {
    out[key] = parsePx(entry.$value, `radius.${key}`);
  }
  return out;
}

function extractElevation(elevationRaw) {
  const convertMode = (modeObj) => {
    const out = {};
    for (const [key, entry] of Object.entries(modeObj)) {
      out[key] = entry.$value;
    }
    return out;
  };
  return {
    light: convertMode(elevationRaw.light),
    dark: convertMode(elevationRaw.dark),
  };
}

function extractPlatform(platformRaw) {
  return {
    touchTarget: {
      iosMin: parsePx(platformRaw.touchTarget.iosMin.$value, "platform.touchTarget.iosMin"),
      androidMin: parsePx(
        platformRaw.touchTarget.androidMin.$value,
        "platform.touchTarget.androidMin",
      ),
      denseChipMinHeight: parsePx(
        platformRaw.touchTarget.denseChipMinHeight.$value,
        "platform.touchTarget.denseChipMinHeight",
      ),
    },
    chrome: {
      topBarHeight: parsePx(platformRaw.chrome.topBarHeight.$value, "platform.chrome.topBarHeight"),
      tabBarHeight: parsePx(platformRaw.chrome.tabBarHeight.$value, "platform.chrome.tabBarHeight"),
      iosStatusBar: parsePx(platformRaw.chrome.iosStatusBar.$value, "platform.chrome.iosStatusBar"),
      iosDynamicIsland: parsePx(
        platformRaw.chrome.iosDynamicIsland.$value,
        "platform.chrome.iosDynamicIsland",
      ),
      iosHomeIndicator: parsePx(
        platformRaw.chrome.iosHomeIndicator.$value,
        "platform.chrome.iosHomeIndicator",
      ),
      androidStatusBar: parsePx(
        platformRaw.chrome.androidStatusBar.$value,
        "platform.chrome.androidStatusBar",
      ),
      androidGestureNav: parsePx(
        platformRaw.chrome.androidGestureNav.$value,
        "platform.chrome.androidGestureNav",
      ),
    },
    sheetDetents: {
      peek: platformRaw.sheetDetents.peek.$value,
      half: platformRaw.sheetDetents.half.$value,
      full: platformRaw.sheetDetents.full.$value,
    },
    breakpoints: {
      compactPhone: parsePx(
        platformRaw.breakpoints.compactPhone.$value,
        "platform.breakpoints.compactPhone",
      ),
      standardPhone: parsePx(
        platformRaw.breakpoints.standardPhone.$value,
        "platform.breakpoints.standardPhone",
      ),
      largePhone: parsePx(
        platformRaw.breakpoints.largePhone.$value,
        "platform.breakpoints.largePhone",
      ),
    },
  };
}

function extractMotion(motionRaw) {
  const duration = {};
  for (const [key, entry] of Object.entries(motionRaw.duration)) {
    duration[key] = parseMs(entry.$value, `motion.duration.${key}`);
  }
  const easing = {};
  for (const [key, entry] of Object.entries(motionRaw.easing)) {
    easing[key] = entry.$value;
  }
  return {
    easing,
    duration,
    haptics: motionRaw.haptics,
    reducedMotion: {
      preserveOpacityColorFlash: Boolean(motionRaw.reducedMotion.preserveOpacityColorFlash),
      disableSpatialSlide: Boolean(motionRaw.reducedMotion.disableSpatialSlide),
      disableShimmerSweep: Boolean(motionRaw.reducedMotion.disableShimmerSweep),
      fallbackDurationMs: parseMs(
        motionRaw.reducedMotion.fallbackDuration,
        "motion.reducedMotion.fallbackDuration",
      ),
    },
  };
}

function extractZIndex(zIndexRaw) {
  const out = {};
  for (const [key, entry] of Object.entries(zIndexRaw)) {
    out[key] = entry.$value;
  }
  return out;
}

function generateTokensTs(raw) {
  const metadata = {
    system: raw.$metadata.system,
    version: raw.$metadata.version,
    status: raw.$metadata.status,
  };
  const lightColors = extractPalette(raw.color.light);
  const darkColors = extractPalette(raw.color.dark);
  const typography = extractTypography(raw.typography);
  const spacing = extractSpacing(raw.spacing);
  const radius = extractRadius(raw.radius);
  const elevation = extractElevation(raw.elevation);
  const platform = extractPlatform(raw.platform);
  const motion = extractMotion(raw.motion);
  const zIndex = extractZIndex(raw.zIndex);

  const lines = [
    "// AUTO-GENERATED FILE — DO NOT EDIT DIRECTLY.",
    "// Source: mobile-ui-handoff/tokens/tokens.json",
    "// Regenerate via: npm --prefix mobile run sync-tokens",
    "",
    'export type ResolvedThemeMode = "light" | "dark";',
    'export type ThemePreference = "light" | "dark" | "system";',
    "",
    `export const TOKENS_METADATA = ${JSON.stringify(metadata, null, 2)} as const;`,
    "",
    "export interface SemanticColorTokens {",
    "  readonly surface: {",
    "    readonly canvas: string;",
    "    readonly surface: string;",
    "    readonly surfaceMuted: string;",
    "    readonly surfaceHover: string;",
    "    readonly scrim: string;",
    "    readonly sheetHandle: string;",
    "  };",
    "  readonly border: {",
    "    readonly default: string;",
    "    readonly strong: string;",
    "    readonly chartSplitLine: string;",
    "  };",
    "  readonly ink: {",
    "    readonly primary: string;",
    "    readonly muted: string;",
    "    readonly subtle: string;",
    "  };",
    "  readonly brand: {",
    "    readonly primary: string;",
    "    readonly primaryHover: string;",
    "    readonly primaryForeground: string;",
    "    readonly accentInk: string;",
    "    readonly accentHover: string;",
    "    readonly accentSoft: string;",
    "  };",
    "  readonly state: {",
    "    readonly disabledBg: string;",
    "    readonly disabledFg: string;",
    "  };",
    "  readonly market: {",
    "    readonly up: string;",
    "    readonly down: string;",
    "    readonly unchanged: string;",
    "  };",
    "  readonly risk: {",
    "    readonly low: string;",
    "    readonly lowSoft: string;",
    "    readonly mid: string;",
    "    readonly midSoft: string;",
    "    readonly high: string;",
    "    readonly highSoft: string;",
    "    readonly neutralFlag: string;",
    "  };",
    "  readonly quintile: {",
    "    readonly q1: string;",
    "    readonly q2: string;",
    "    readonly q3: string;",
    "    readonly q4: string;",
    "    readonly q5: string;",
    "  };",
    "}",
    "",
    `export const LIGHT_COLORS: SemanticColorTokens = ${JSON.stringify(lightColors, null, 2)} as const;`,
    "",
    `export const DARK_COLORS: SemanticColorTokens = ${JSON.stringify(darkColors, null, 2)} as const;`,
    "",
    `export const SPACING = ${JSON.stringify(spacing, null, 2)} as const;`,
    "export type SpacingTokens = typeof SPACING;",
    "",
    `export const RADIUS = ${JSON.stringify(radius, null, 2)} as const;`,
    "export type RadiusTokens = typeof RADIUS;",
    "",
    `export const ELEVATION = ${JSON.stringify(elevation, null, 2)} as const;`,
    "export type ElevationTokens = typeof ELEVATION;",
    "",
    `export const TYPOGRAPHY = ${JSON.stringify(typography, null, 2)} as const;`,
    "export type TypographyTokens = typeof TYPOGRAPHY;",
    "",
    `export const PLATFORM_TOKENS = ${JSON.stringify(platform, null, 2)} as const;`,
    "export type PlatformTokens = typeof PLATFORM_TOKENS;",
    "",
    `export const MOTION_TOKENS = ${JSON.stringify(motion, null, 2)} as const;`,
    "export type MotionTokens = typeof MOTION_TOKENS;",
    "",
    `export const Z_INDEX = ${JSON.stringify(zIndex, null, 2)} as const;`,
    "export type ZIndexTokens = typeof Z_INDEX;",
    "",
  ];

  return lines.join("\n");
}

function main() {
  const args = new Set(process.argv.slice(2));
  const checkOnly = args.has("--check");

  if (!fs.existsSync(SOURCE_TOKENS_PATH)) {
    console.error(`sync-tokens: missing source file at ${SOURCE_TOKENS_PATH}`);
    process.exit(1);
  }

  const rawTokens = JSON.parse(fs.readFileSync(SOURCE_TOKENS_PATH, "utf8"));
  const generated = generateTokensTs(rawTokens);

  if (checkOnly) {
    if (!fs.existsSync(TARGET_TS_PATH)) {
      console.error(`sync-tokens: missing generated file at ${TARGET_TS_PATH}`);
      process.exit(1);
    }
    const existing = fs.readFileSync(TARGET_TS_PATH, "utf8").replace(/\r\n/g, "\n");
    if (existing !== generated) {
      console.error(
        "sync-tokens: drift detected between tokens.json and tokens.generated.ts. Run: npm --prefix mobile run sync-tokens",
      );
      process.exit(1);
    }
    console.log("sync-tokens: OK (tokens.generated.ts matches tokens.json)");
    process.exit(0);
  }

  fs.mkdirSync(path.dirname(TARGET_TS_PATH), { recursive: true });
  fs.writeFileSync(TARGET_TS_PATH, generated, "utf8");
  console.log(`sync-tokens: wrote ${path.relative(REPO_ROOT, TARGET_TS_PATH)}`);
}

main();
