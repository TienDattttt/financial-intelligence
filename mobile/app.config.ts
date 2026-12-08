import type { ConfigContext, ExpoConfig } from "expo/config";

const FACE_ID_USAGE_DESCRIPTION_VI =
  "FinIntel sử dụng Face ID để mở khóa nhanh phiên đăng nhập đã xác thực trên thiết bị này.";

function resolveWebDomain(): string {
  const raw = process.env.EXPO_PUBLIC_WEB_DOMAIN?.trim() || "app.finintel.vn";
  const normalized = raw
    .replace(/^https?:\/\//i, "")
    .replace(/\/.*$/, "")
    .replace(/:\d+$/, "")
    .toLowerCase();
  return normalized || "app.finintel.vn";
}

export default ({ config }: ConfigContext): ExpoConfig => {
  const webDomain = resolveWebDomain();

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
    },
    ios: {
      supportsTablet: true,
      bundleIdentifier: "vn.finintel.mobile",
      deploymentTarget: "16.4",
      associatedDomains: [`applinks:${webDomain}`],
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
      adaptiveIcon: {
        foregroundImage: "./assets/adaptive-icon.png",
        backgroundColor: "#ffffff",
      },
      intentFilters: [
        {
          action: "VIEW",
          autoVerify: true,
          data: [
            {
              scheme: "https",
              host: webDomain,
              pathPrefix: "/companies",
            },
            {
              scheme: "https",
              host: webDomain,
              pathPrefix: "/auth/reset-password",
            },
            {
              scheme: "https",
              host: webDomain,
              pathPrefix: "/alerts",
            },
            {
              scheme: "https",
              host: webDomain,
              pathPrefix: "/investigations",
            },
          ],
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
    ],
    experiments: {
      typedRoutes: true,
    },
    extra: {
      ...(config.extra ?? {}),
      webDomain,
    },
  };
};
