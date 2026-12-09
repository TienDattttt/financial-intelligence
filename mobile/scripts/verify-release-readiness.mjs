#!/usr/bin/env node
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const MOBILE_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(MOBILE_ROOT, "..");

const UUID_V4_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const PNG_MAGIC = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);

const EXPO_TEMPLATE_PLACEHOLDER_SHA256 = new Set([
  "74c64047eb557b1341bba7a2831eedde9ddb705e6451a9ad9f5552bf558f13de",
  "5f4c0a732b6325bf4071d9124d2ae67e037cb24fcc9c482ef82bea742109a3b8",
  "24272cdaeff82cc5facdaccd982a6f05b60c4504704bbf94c19a6388659880bb",
]);

const ASSET_SPECS = [
  { name: "icon.png", width: 1024, height: 1024, colorType: 2 },
  { name: "adaptive-icon.png", width: 1024, height: 1024, colorType: 6 },
  { name: "splash-icon.png", width: 1024, height: 1024, colorType: 6 },
  { name: "favicon.png", width: 48, height: 48, colorType: 6 },
];

const args = new Set(process.argv.slice(2));
const strictStore = args.has("--strict-store");
const apkMode = args.has("--apk");

const failures = [];

function checkEasJson() {
  const easPath = path.join(MOBILE_ROOT, "eas.json");
  if (!fs.existsSync(easPath)) {
    failures.push("Missing mobile/eas.json.");
    return;
  }
  const raw = fs.readFileSync(easPath, "utf8");
  if (/\b(EXPO_TOKEN|ghp_|sk_live_|AIza|ascAppId|appleId|serviceAccountKeyPath)\b/.test(raw)) {
    failures.push("mobile/eas.json contains hardcoded secret or store credential identifiers.");
  }
  const eas = JSON.parse(raw);
  const devEnv = eas?.build?.development?.env;
  if (!devEnv?.EXPO_PUBLIC_API_BASE_URL || !devEnv?.EXPO_PUBLIC_WEB_DOMAIN) {
    failures.push("mobile/eas.json build.development.env must define EXPO_PUBLIC_API_BASE_URL and EXPO_PUBLIC_WEB_DOMAIN.");
  }
  for (const profile of ["development-testflight", "preview", "apk", "production"]) {
    const env = eas?.build?.[profile]?.env;
    const apiUrl = String(env?.EXPO_PUBLIC_API_BASE_URL ?? "");
    const webDomain = String(env?.EXPO_PUBLIC_WEB_DOMAIN ?? "");
    if (!apiUrl.startsWith("https://") || /localhost|127\.0\.0\.1/.test(apiUrl)) {
      failures.push(`mobile/eas.json build.${profile}.env.EXPO_PUBLIC_API_BASE_URL must be an https:// non-localhost origin.`);
    }
    if (!webDomain || /localhost|127\.0\.0\.1/.test(webDomain)) {
      failures.push(`mobile/eas.json build.${profile}.env.EXPO_PUBLIC_WEB_DOMAIN must be a non-localhost domain.`);
    }
  }
  if (eas?.build?.apk?.distribution !== "internal" || eas?.build?.apk?.android?.buildType !== "apk") {
    failures.push("mobile/eas.json build.apk must declare distribution='internal' and android.buildType='apk'.");
  }
  if (eas?.build?.preview?.android?.buildType !== "apk") {
    failures.push("mobile/eas.json build.preview.android.buildType must be 'apk' for direct Android installation.");
  }
}

function checkAppAndMetroConfig() {
  const appConfigPath = path.join(MOBILE_ROOT, "app.config.ts");
  const metroPath = path.join(MOBILE_ROOT, "metro.config.js");
  if (!fs.existsSync(appConfigPath)) {
    failures.push("Missing mobile/app.config.ts.");
  } else {
    const rawApp = fs.readFileSync(appConfigPath, "utf8");
    if (!rawApp.includes("@sentry/react-native/expo") || !rawApp.includes("disableAutoUpload")) {
      failures.push("mobile/app.config.ts must register @sentry/react-native/expo with conditional disableAutoUpload.");
    }
    if (/[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}/i.test(rawApp)) {
      failures.push("mobile/app.config.ts must not contain a hardcoded UUID literal for extra.eas.projectId.");
    }
  }
  if (!fs.existsSync(metroPath)) {
    failures.push("Missing mobile/metro.config.js.");
  } else {
    const rawMetro = fs.readFileSync(metroPath, "utf8");
    if (!rawMetro.includes("getSentryExpoConfig") || !rawMetro.includes("includeWebReplay: false")) {
      failures.push("mobile/metro.config.js must use getSentryExpoConfig with includeWebReplay: false.");
    }
  }
}

function checkBrandAssets() {
  const seenHashes = new Map();
  for (const spec of ASSET_SPECS) {
    const assetPath = path.join(MOBILE_ROOT, "assets", spec.name);
    if (!fs.existsSync(assetPath)) {
      failures.push(`Missing brand asset mobile/assets/${spec.name}.`);
      continue;
    }
    const buf = fs.readFileSync(assetPath);
    if (buf.length < 33 || !buf.subarray(0, 8).equals(PNG_MAGIC) || buf.subarray(12, 16).toString("ascii") !== "IHDR") {
      failures.push(`mobile/assets/${spec.name} is not a valid PNG file.`);
      continue;
    }
    const width = buf.readUInt32BE(16);
    const height = buf.readUInt32BE(20);
    const bitDepth = buf.readUInt8(24);
    const colorType = buf.readUInt8(25);
    if (width !== spec.width || height !== spec.height || bitDepth !== 8 || colorType !== spec.colorType) {
      failures.push(
        `mobile/assets/${spec.name} header mismatch: got ${width}x${height} depth=${bitDepth} colorType=${colorType}, expected ${spec.width}x${spec.height} depth=8 colorType=${spec.colorType}.`,
      );
    }
    const sha256 = crypto.createHash("sha256").update(buf).digest("hex");
    if (EXPO_TEMPLATE_PLACEHOLDER_SHA256.has(sha256)) {
      failures.push(`mobile/assets/${spec.name} is still an unbranded Expo wireframe placeholder (${sha256}).`);
    }
    if (seenHashes.has(sha256)) {
      failures.push(`mobile/assets/${spec.name} duplicates ${seenHashes.get(sha256)} (${sha256}).`);
    }
    seenHashes.set(sha256, spec.name);
  }
}

function checkStrictStoreGates() {
  const projectId =
    process.env.EXPO_PUBLIC_EAS_PROJECT_ID?.trim() ||
    process.env.EAS_PROJECT_ID?.trim() ||
    "";
  if (!UUID_V4_RE.test(projectId)) {
    failures.push(
      "Strict store gate: EAS_PROJECT_ID or EXPO_PUBLIC_EAS_PROJECT_ID must be set to a valid UUID.",
    );
  }

  const aasaPath = path.join(
    REPO_ROOT,
    "frontend",
    "public",
    ".well-known",
    "apple-app-site-association",
  );
  if (!fs.existsSync(aasaPath)) {
    failures.push("Strict store gate: missing frontend/public/.well-known/apple-app-site-association.");
  } else {
    const rawAasa = fs.readFileSync(aasaPath, "utf8");
    if (rawAasa.includes("TEAM_ID_PENDING") || !/"[A-Z0-9]{10}\.vn\.finintel\.mobile"/.test(rawAasa)) {
      failures.push(
        "Strict store gate: apple-app-site-association still has TEAM_ID_PENDING or missing 10-char Apple Team ID.",
      );
    }
  }

  const assetLinksPath = path.join(
    REPO_ROOT,
    "frontend",
    "public",
    ".well-known",
    "assetlinks.json",
  );
  if (!fs.existsSync(assetLinksPath)) {
    failures.push("Strict store gate: missing frontend/public/.well-known/assetlinks.json.");
  } else {
    const rawLinks = fs.readFileSync(assetLinksPath, "utf8");
    if (
      /00:00:00:00:00:00:00:00/.test(rawLinks) ||
      !/"([0-9A-F]{2}:){31}[0-9A-F]{2}"/i.test(rawLinks)
    ) {
      failures.push(
        "Strict store gate: assetlinks.json still contains placeholder 00:00:... SHA-256 fingerprint.",
      );
    }
  }
}

checkEasJson();
checkAppAndMetroConfig();
checkBrandAssets();
if (strictStore) {
  checkStrictStoreGates();
}

if (failures.length > 0) {
  console.error("FinIntel Mobile Release Readiness Check FAILED:");
  for (const msg of failures) {
    console.error(`  - ${msg}`);
  }
  process.exit(1);
}

const modeLabel = strictStore ? "strict-store" : apkMode ? "apk" : "ci";
console.log(
  `FinIntel Mobile Release Readiness Check PASSED (${modeLabel} mode).`,
);
