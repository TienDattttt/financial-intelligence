import fs from "node:fs";
import path from "node:path";
import type { ConfigContext, ExpoConfig } from "expo/config";

const FACE_ID_USAGE_DESCRIPTION_VI =
  "FinIntel sử dụng Face ID để mở khóa nhanh phiên đăng nhập đã xác thực trên thiết bị này.";

const UUID_V4_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const UNIVERSAL_LINK_PATH_PREFIXES = [
  "/companies",
  "/auth/reset-password",
  "/auth/verify-email",
  "/verify-email",
  "/alerts",
  "/investigations",
] as const;

function normalizeHostname(raw: string): string {
  return raw
    .trim()
    .replace(/^https?:\/\//i, "")
    .replace(/\/.*$/, "")
    .replace(/:\d+$/, "")
    .trim()
    .toLowerCase();
}

export function resolveWebDomain(env: NodeJS.ProcessEnv = process.env): string {
  const raw = env.EXPO_PUBLIC_WEB_DOMAIN?.trim() || "app.finintel.vn";
  return normalizeHostname(raw) || "app.finintel.vn";
}

export function resolveAssociatedWebDomains(
  primaryDomain: string,
  env: NodeJS.ProcessEnv = process.env,
): string[] {
  const seen = new Set<string>([primaryDomain]);
  const rawAdditional = env.EXPO_PUBLIC_ADDITIONAL_WEB_DOMAINS?.trim() || "";
  if (rawAdditional) {
    for (const part of rawAdditional.split(",")) {
      const normalized = normalizeHostname(part);
      if (normalized) {
        seen.add(normalized);
      }
    }
  }
  return Array.from(seen);
}

export function resolveEasProjectId(
  env: NodeJS.ProcessEnv = process.env,
): string | undefined {
  const raw =
    env.EXPO_PUBLIC_EAS_PROJECT_ID?.trim() || env.EAS_PROJECT_ID?.trim() || "";
  if (!raw) {
    return undefined;
  }
  if (!UUID_V4_RE.test(raw)) {
    throw new Error(
      "Invalid EAS_PROJECT_ID / EXPO_PUBLIC_EAS_PROJECT_ID: expected a valid UUID.",
    );
  }
  return raw.toLowerCase();
}

export function resolveEasUpdatesUrl(
  projectId: string | undefined,
  env: NodeJS.ProcessEnv = process.env,
): string | undefined {
  const rawUrl = env.EXPO_PUBLIC_EAS_UPDATES_URL?.trim() || "";
  if (rawUrl) {
    if (!/^https:\/\/[a-z0-9.-]+/i.test(rawUrl)) {
      throw new Error(
        "Invalid EXPO_PUBLIC_EAS_UPDATES_URL: expected an https:// URL.",
      );
    }
    return rawUrl;
  }
  return projectId ? `https://u.expo.dev/${projectId}` : undefined;
}

export function resolveGoogleServicesFile(
  projectRoot: string,
  env: NodeJS.ProcessEnv = process.env,
): string | undefined {
  const raw = env.GOOGLE_SERVICES_JSON?.trim() || "";
  if (!raw) {
    return undefined;
  }
  const resolved = path.isAbsolute(raw) ? raw : path.resolve(projectRoot, raw);
  return fs.existsSync(resolved) ? raw : undefined;
}

export default ({ config, projectRoot }: ConfigContext): ExpoConfig => {
  const effectiveRoot = projectRoot || __dirname;
  const webDomain = resolveWebDomain();
  const associatedDomains = resolveAssociatedWebDomains(webDomain);
  const projectId = resolveEasProjectId();
  const updatesUrl = resolveEasUpdatesUrl(projectId);
  const googleServicesFile = resolveGoogleServicesFile(effectiveRoot);

  const sentryOrg = process.env.SENTRY_ORG?.trim() || "";
  const sentryProject = process.env.SENTRY_PROJECT?.trim() || "";
  const sentryAuthToken = process.env.SENTRY_AUTH_TOKEN?.trim() || "";
  const sentryUrl = process.env.SENTRY_URL?.trim() || "";
  const hasSentryUploadCredentials = Boolean(
    sentryOrg && sentryProject && sentryAuthToken,
  );

  const existingEas = (
    config.extra as { eas?: Record<string, unknown> } | undefined
  )?.eas;

  return {
    ...config,
    name: "FinIntel Continuity",
    slug: "finintel-mobile",
    scheme: "finintel",
    version: "1.0.0",
    orientation: "portrait",
    icon: "./assets/icon.png",
    userInterfaceStyle: "automatic",
    runtimeVersion: {
      policy: "appVersion",
    },
    updates: {
      fallbackToCacheTimeout: 0,
      ...(updatesUrl ? { url: updatesUrl } : {}),
    },
    ios: {
      supportsTablet: true,
      bundleIdentifier: "vn.finintel.mobile",
      deploymentTarget: "16.4",
      associatedDomains: associatedDomains.map((host) => `applinks:${host}`),
      infoPlist: {
        ITSAppUsesNonExemptEncryption: false,
        NSFaceIDUsageDescription: FACE_ID_USAGE_DESCRIPTION_VI,
      },
      privacyManifests: {
        NSPrivacyTracking: false,
        NSPrivacyTrackingDomains: [],
        NSPrivacyAccessedAPITypes: [
          {
            NSPrivacyAccessedAPIType: "NSPrivacyAccessedAPICategoryUserDefaults",
            NSPrivacyAccessedAPITypeReasons: ["CA92.1"],
          },
          {
            NSPrivacyAccessedAPIType: "NSPrivacyAccessedAPICategoryFileTimestamp",
            NSPrivacyAccessedAPITypeReasons: ["C617.1"],
          },
          {
            NSPrivacyAccessedAPIType: "NSPrivacyAccessedAPICategorySystemBootTime",
            NSPrivacyAccessedAPITypeReasons: ["35F9.1"],
          },
        ],
      },
    },
    android: {
      package: "vn.finintel.mobile",
      allowBackup: false,
      ...(googleServicesFile ? { googleServicesFile } : {}),
      adaptiveIcon: {
        foregroundImage: "./assets/adaptive-icon.png",
        backgroundColor: "#163a5f",
      },
      intentFilters: [
        {
          action: "VIEW",
          autoVerify: true,
          data: associatedDomains.flatMap((host) =>
            UNIVERSAL_LINK_PATH_PREFIXES.map((pathPrefix) => ({
              scheme: "https",
              host,
              pathPrefix,
            })),
          ),
          category: ["BROWSABLE", "DEFAULT"],
        },
      ],
    },
    web: {
      bundler: "metro",
      output: "single",
      favicon: "./assets/favicon.png",
    },
    plugins: [
      "expo-router",
      [
        "expo-build-properties",
        {
          android: {
            compileSdkVersion: 37,
            targetSdkVersion: 36,
            buildToolsVersion: "37.0.0",
            enableMinifyInReleaseBuilds: true,
            enableShrinkResourcesInReleaseBuilds: true,
          },
        },
      ],
      [
        "expo-splash-screen",
        {
          image: "./assets/splash-icon.png",
          imageWidth: 200,
          resizeMode: "contain",
          backgroundColor: "#f8fafc",
          dark: {
            image: "./assets/splash-icon.png",
            backgroundColor: "#0b0f14",
          },
        },
      ],
      [
        "expo-secure-store",
        {
          configureAndroidBackup: false,
          faceIDPermission: FACE_ID_USAGE_DESCRIPTION_VI,
        },
      ],
      [
        "expo-local-authentication",
        {
          faceIDPermission: FACE_ID_USAGE_DESCRIPTION_VI,
        },
      ],
      "expo-sqlite",
      "expo-font",
      "expo-notifications",
      [
        "@sentry/react-native/expo",
        {
          ...(sentryOrg ? { organization: sentryOrg } : {}),
          ...(sentryProject ? { project: sentryProject } : {}),
          ...(sentryUrl ? { url: sentryUrl } : {}),
          disableAutoUpload: !hasSentryUploadCredentials,
        },
      ],
    ],
    experiments: {
      typedRoutes: true,
    },
    extra: {
      ...(config.extra ?? {}),
      webDomain,
      ...(projectId
        ? {
            eas: {
              ...(existingEas ?? {}),
              projectId,
            },
          }
        : {}),
    },
  };
};
