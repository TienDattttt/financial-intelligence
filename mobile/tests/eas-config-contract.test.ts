import fs from "node:fs";
import path from "node:path";
import type { ConfigContext, ExpoConfig } from "expo/config";

const MOBILE_ROOT = path.resolve(__dirname, "..");

type AppConfigFactory = (ctx: ConfigContext) => ExpoConfig;

interface EasJsonShape {
  cli?: {
    version?: string;
    appVersionSource?: string;
  };
  build?: Record<
    string,
    {
      developmentClient?: boolean;
      autoIncrement?: boolean;
      distribution?: string;
      channel?: string;
    }
  >;
  submit?: {
    "development-testflight"?: Record<string, unknown>;
    production?: {
      ios?: Record<string, unknown>;
      android?: {
        track?: string;
        serviceAccountKeyPath?: string;
      };
    };
  };
}

function evaluateAppConfig(
  envOverrides: Record<string, string | undefined> = {},
): ExpoConfig {
  const configPath = path.join(MOBILE_ROOT, "app.config.ts");
  const prevValues: Record<string, string | undefined> = {};

  for (const [key, val] of Object.entries(envOverrides)) {
    prevValues[key] = process.env[key];
    if (val === undefined) {
      delete process.env[key];
    } else {
      process.env[key] = val;
    }
  }

  try {
    const loaded: unknown = jest.requireActual(configPath);
    const maybeModule = loaded as { default?: AppConfigFactory } | AppConfigFactory;
    const factory = typeof maybeModule === "function" ? maybeModule : maybeModule.default;
    expect(typeof factory).toBe("function");

    return (factory as AppConfigFactory)({
      config: {} as ExpoConfig,
      projectRoot: MOBILE_ROOT,
      staticConfigPath: null,
      packageJsonPath: path.join(MOBILE_ROOT, "package.json"),
    });
  } finally {
    for (const [key, prev] of Object.entries(prevValues)) {
      if (prev === undefined) {
        delete process.env[key];
      } else {
        process.env[key] = prev;
      }
    }
  }
}

describe("EAS configuration, archive hygiene & app.config.ts store contract", () => {
  it("validates mobile/eas.json profiles, channels, internal Android submit track, and zero hardcoded secrets", () => {
    const easPath = path.join(MOBILE_ROOT, "eas.json");
    expect(fs.existsSync(easPath)).toBe(true);

    const rawEas = fs.readFileSync(easPath, "utf8");
    const eas = JSON.parse(rawEas) as EasJsonShape;

    expect(eas.cli?.appVersionSource).toBe("remote");

    expect(eas.build?.development).toMatchObject({
      developmentClient: true,
      autoIncrement: true,
      distribution: "internal",
      channel: "development",
    });
    expect(eas.build?.["development-testflight"]).toMatchObject({
      developmentClient: true,
      autoIncrement: true,
      distribution: "store",
      channel: "development",
    });
    expect(eas.build?.preview?.channel).toBe("preview");
    expect(eas.build?.production?.channel).toBe("production");
    expect(eas.build?.production?.autoIncrement).toBe(true);

    expect(eas.submit?.["development-testflight"]).toEqual({});
    expect(eas.submit?.production?.android?.track).toBe("internal");
    expect(eas.submit?.production?.android?.serviceAccountKeyPath).toBeUndefined();

    // Never hardcode Apple IDs, emails, ascAppId, or tokens in eas.json.
    expect(rawEas).not.toMatch(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i);
    expect(rawEas).not.toContain("ascAppId");
    expect(rawEas).not.toContain("appleId");
    expect(rawEas).not.toContain("serviceAccountKeyPath");
    expect(rawEas).not.toMatch(/\b(EXPO_TOKEN|ghp_|sk_live_|AIza)\b/);
  });

  it("validates mobile/.easignore excludes parent workspace, secrets, signing keys, and local build binaries", () => {
    const easIgnorePath = path.join(MOBILE_ROOT, ".easignore");
    expect(fs.existsSync(easIgnorePath)).toBe(true);

    const rules = fs
      .readFileSync(easIgnorePath, "utf8")
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line.length > 0 && !line.startsWith("#"));

    const requiredExclusions = [
      "../**",
      "android/",
      "ios/",
      ".env*",
      "*.p8",
      "*.p12",
      "*.jks",
      "*.keystore",
      "*service-account*.json",
      "*.apk",
      "*.aab",
      "*.ipa",
      ".expo-verify*/",
      ".superpowers/",
    ];

    for (const pattern of requiredExclusions) {
      expect(rules).toContain(pattern);
    }

    const gitIgnorePath = path.join(MOBILE_ROOT, ".gitignore");
    expect(fs.existsSync(gitIgnorePath)).toBe(true);
    const gitRules = fs
      .readFileSync(gitIgnorePath, "utf8")
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line.length > 0 && !line.startsWith("#"));

    expect(gitRules).toContain("/android");
    expect(gitRules).toContain("/ios");
  });

  it("validates evaluated mobile/app.config.ts OTA, privacy, security flags, and zero invented projectId", () => {
    const cfg = evaluateAppConfig({ EXPO_PUBLIC_WEB_DOMAIN: undefined });

    expect(cfg.runtimeVersion).toEqual({ policy: "appVersion" });
    expect(cfg.updates?.fallbackToCacheTimeout).toBe(0);
    expect(cfg.updates?.url).toBeUndefined();

    const apiTypes = cfg.ios?.privacyManifests?.NSPrivacyAccessedAPITypes ?? [];
    expect(apiTypes.length).toBeGreaterThanOrEqual(3);
    expect(cfg.ios?.associatedDomains).toEqual(["applinks:app.finintel.vn"]);

    expect(cfg.android?.allowBackup).toBe(false);

    const extraEas = (cfg.extra as { eas?: { projectId?: string } } | undefined)?.eas;
    expect(extraEas?.projectId).toBeUndefined();
  });

  it("injects extra.eas.projectId, updates.url, googleServicesFile, and Sentry auto-upload toggle dynamically from env", () => {
    const validUuid = "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d";
    const tmpGoogleServices = path.join(MOBILE_ROOT, "package.json");
    const cfg = evaluateAppConfig({
      EAS_PROJECT_ID: validUuid,
      EXPO_PUBLIC_EAS_PROJECT_ID: undefined,
      EXPO_PUBLIC_EAS_UPDATES_URL: undefined,
      GOOGLE_SERVICES_JSON: tmpGoogleServices,
      SENTRY_ORG: undefined,
      SENTRY_PROJECT: undefined,
      SENTRY_AUTH_TOKEN: undefined,
    });

    expect((cfg.extra as { eas?: { projectId?: string } })?.eas?.projectId).toBe(validUuid);
    expect(cfg.updates?.url).toBe(`https://u.expo.dev/${validUuid}`);
    expect(cfg.android?.googleServicesFile).toBe(tmpGoogleServices);

    const sentryPlugin = (cfg.plugins ?? []).find(
      (p): p is [string, Record<string, unknown>] =>
        Array.isArray(p) && p[0] === "@sentry/react-native/expo",
    );
    expect(sentryPlugin).toBeDefined();
    expect(sentryPlugin?.[1]?.disableAutoUpload).toBe(true);
    expect(sentryPlugin?.[1]?.authToken).toBeUndefined();

    const cfgWithSentry = evaluateAppConfig({
      SENTRY_ORG: "finintel-org",
      SENTRY_PROJECT: "finintel-mobile",
      SENTRY_AUTH_TOKEN: "sntrys_ci_token",
    });
    const activeSentry = (cfgWithSentry.plugins ?? []).find(
      (p): p is [string, Record<string, unknown>] =>
        Array.isArray(p) && p[0] === "@sentry/react-native/expo",
    );
    expect(activeSentry?.[1]).toMatchObject({
      organization: "finintel-org",
      project: "finintel-mobile",
      disableAutoUpload: false,
    });
    expect(activeSentry?.[1]?.authToken).toBeUndefined();

    expect(() =>
      evaluateAppConfig({ EAS_PROJECT_ID: "TEAM_ID_PENDING_NOT_A_UUID" }),
    ).toThrow(/EAS_PROJECT_ID/i);
  });

  it("declares explicit non-localhost production/preview env blocks in eas.json, Sentry Metro wrapper, and port 8010 in gen:api-types", () => {
    const eas = JSON.parse(fs.readFileSync(path.join(MOBILE_ROOT, "eas.json"), "utf8")) as {
      build?: Record<string, { env?: Record<string, string> }>;
    };
    expect(eas.build?.development?.env?.EXPO_PUBLIC_API_BASE_URL).toBe("http://127.0.0.1:8010");
    expect(eas.build?.development?.env?.EXPO_PUBLIC_WEB_DOMAIN).toBe("app.finintel.vn");
    for (const profileName of ["development-testflight", "preview", "production"]) {
      const env = eas.build?.[profileName]?.env;
      expect(env?.EXPO_PUBLIC_API_BASE_URL).toBe("https://api.finintel.vn");
      expect(env?.EXPO_PUBLIC_WEB_DOMAIN).toBe("app.finintel.vn");
    }

    const metroRaw = fs.readFileSync(path.join(MOBILE_ROOT, "metro.config.js"), "utf8");
    expect(metroRaw).toContain("getSentryExpoConfig");
    expect(metroRaw).toContain("includeWebReplay: false");

    const pkg = JSON.parse(fs.readFileSync(path.join(MOBILE_ROOT, "package.json"), "utf8")) as {
      scripts?: Record<string, string>;
    };
    expect(pkg.scripts?.["gen:api-types"]).toContain("127.0.0.1:8010/openapi.json");
  });
});
