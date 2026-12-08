import fs from "node:fs";
import path from "node:path";
import type { ConfigContext, ExpoConfig } from "expo/config";

const MOBILE_ROOT = path.resolve(__dirname, "..");

type AppConfigFactory = (ctx: ConfigContext) => ExpoConfig;

function loadAppConfig(envOverrides: Record<string, string | undefined> = {}): ExpoConfig {
  const configPath = path.join(MOBILE_ROOT, "app.config.ts");
  expect(fs.existsSync(configPath)).toBe(true);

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
    const factory =
      typeof maybeModule === "function" ? maybeModule : maybeModule.default;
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

describe("FinIntel Mobile SDK 58 config, EAS & workspace baseline", () => {
  it("exports dynamic app.config.ts with Store-compliant metadata and runtimeVersion", () => {
    const cfg = loadAppConfig({ EXPO_PUBLIC_WEB_DOMAIN: undefined });

    expect(cfg.name).toBe("FinIntel Continuity");
    expect(cfg.slug).toBe("finintel-mobile");
    expect(cfg.scheme).toBe("finintel");
    expect(cfg.version).toBe("1.0.0");
    expect(cfg.runtimeVersion).toEqual({ policy: "appVersion" });
  });

  it("configures iOS bundleIdentifier, encryption exemption, Face ID usage, Privacy Manifests, and associatedDomains", () => {
    const cfg = loadAppConfig({ EXPO_PUBLIC_WEB_DOMAIN: undefined });

    expect(cfg.ios?.bundleIdentifier).toBe("vn.finintel.mobile");
    expect(cfg.ios?.deploymentTarget).toBe("16.4");
    expect(cfg.ios?.infoPlist?.ITSAppUsesNonExemptEncryption).toBe(false);
    expect(typeof cfg.ios?.infoPlist?.NSFaceIDUsageDescription).toBe("string");
    expect((cfg.ios?.infoPlist?.NSFaceIDUsageDescription as string).trim().length).toBeGreaterThan(10);

    const apiTypes = cfg.ios?.privacyManifests?.NSPrivacyAccessedAPITypes ?? [];
    expect(apiTypes).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          NSPrivacyAccessedAPIType: "NSPrivacyAccessedAPICategoryUserDefaults",
          NSPrivacyAccessedAPITypeReasons: expect.arrayContaining(["CA92.1"]),
        }),
        expect.objectContaining({
          NSPrivacyAccessedAPIType: "NSPrivacyAccessedAPICategoryFileTimestamp",
          NSPrivacyAccessedAPITypeReasons: expect.arrayContaining(["C617.1"]),
        }),
        expect.objectContaining({
          NSPrivacyAccessedAPIType: "NSPrivacyAccessedAPICategorySystemBootTime",
          NSPrivacyAccessedAPITypeReasons: expect.arrayContaining(["35F9.1"]),
        }),
      ]),
    );

    expect(cfg.ios?.associatedDomains).toEqual(["applinks:app.finintel.vn"]);

    const customDomainCfg = loadAppConfig({
      EXPO_PUBLIC_WEB_DOMAIN: "https://staging.finintel.vn/",
    });
    expect(customDomainCfg.ios?.associatedDomains).toEqual(["applinks:staging.finintel.vn"]);
  });

  it("configures Android package, SDK 58 compile/target APIs (37/36), R8 minify, and strictly scoped App Links (never /*)", () => {
    const cfg = loadAppConfig({ EXPO_PUBLIC_WEB_DOMAIN: "app.finintel.vn" });

    expect(cfg.android?.package).toBe("vn.finintel.mobile");

    const buildPropsPlugin = (cfg.plugins ?? []).find(
      (
        entry,
      ): entry is [
        string,
        {
          android?: {
            compileSdkVersion?: number;
            targetSdkVersion?: number;
            buildToolsVersion?: string;
            enableMinifyInReleaseBuilds?: boolean;
            enableShrinkResourcesInReleaseBuilds?: boolean;
            enableProguardInReleaseBuilds?: boolean;
          };
        },
      ] => Array.isArray(entry) && entry[0] === "expo-build-properties",
    );
    expect(buildPropsPlugin).toBeDefined();
    expect(buildPropsPlugin?.[1].android?.compileSdkVersion).toBe(37);
    expect(buildPropsPlugin?.[1].android?.targetSdkVersion).toBeGreaterThanOrEqual(36);
    expect(buildPropsPlugin?.[1].android?.buildToolsVersion).toBe("37.0.0");
    expect(buildPropsPlugin?.[1].android?.enableMinifyInReleaseBuilds).toBe(true);
    expect(buildPropsPlugin?.[1].android?.enableShrinkResourcesInReleaseBuilds).toBe(true);
    expect(buildPropsPlugin?.[1].android?.enableProguardInReleaseBuilds).toBeUndefined();

    const filters = cfg.android?.intentFilters ?? [];
    expect(filters.length).toBeGreaterThan(0);

    const allDataEntries = filters.flatMap((filter) => {
      const data = filter.data;
      if (!data) return [];
      return Array.isArray(data) ? data : [data];
    });

    const paths = allDataEntries
      .map((entry) => entry.pathPrefix ?? entry.path ?? entry.pathPattern ?? "")
      .filter(Boolean);

    expect(paths).toEqual(
      expect.arrayContaining(["/companies", "/auth/reset-password", "/alerts", "/investigations"]),
    );
    for (const entry of allDataEntries) {
      expect(entry.scheme).toBe("https");
      expect(entry.host).toBe("app.finintel.vn");
      const rawPath = entry.pathPrefix ?? entry.path ?? entry.pathPattern ?? "";
      expect(rawPath).not.toBe("/*");
      expect(rawPath).not.toBe("/");
      expect(rawPath).not.toContain("*");
    }
  });

  it("defines eas.json with remote appVersionSource and development/preview/production channels", () => {
    const easPath = path.join(MOBILE_ROOT, "eas.json");
    expect(fs.existsSync(easPath)).toBe(true);

    const eas = JSON.parse(fs.readFileSync(easPath, "utf8")) as {
      cli?: { version?: string; appVersionSource?: string };
      build?: Record<
        string,
        {
          developmentClient?: boolean;
          distribution?: string;
          channel?: string;
          autoIncrement?: boolean;
        }
      >;
    };

    expect(eas.cli?.version).toBe(">= 16.0.1");
    expect(eas.cli?.appVersionSource).toBe("remote");
    expect(eas.build?.development).toMatchObject({
      developmentClient: true,
      distribution: "internal",
      channel: "development",
    });
    expect(eas.build?.preview).toMatchObject({
      distribution: "internal",
      channel: "preview",
    });
    expect(eas.build?.production).toMatchObject({
      autoIncrement: true,
      channel: "production",
    });
  });

  it("defines .easignore and .gitignore excluding secrets, tests, artifacts, and parent workspace", () => {
    const easIgnorePath = path.join(MOBILE_ROOT, ".easignore");
    expect(fs.existsSync(easIgnorePath)).toBe(true);
    const easIgnoreLines = fs
      .readFileSync(easIgnorePath, "utf8")
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line && !line.startsWith("#"));

    for (const requiredPattern of [
      ".env*",
      "*.p8",
      "*.p12",
      "*.jks",
      "*.keystore",
      "coverage/",
      "tests/",
      ".expo/",
      "../**",
      "node_modules/",
      "android/",
      "ios/",
    ]) {
      expect(easIgnoreLines).toContain(requiredPattern);
    }

    const gitIgnorePath = path.join(MOBILE_ROOT, ".gitignore");
    expect(fs.existsSync(gitIgnorePath)).toBe(true);
    const gitIgnoreLines = fs
      .readFileSync(gitIgnorePath, "utf8")
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line && !line.startsWith("#"));

    for (const requiredGitPattern of [
      "node_modules/",
      "/android",
      "/ios",
      ".expo/",
      "dist/",
      "web-build/",
      "coverage/",
      "*.log",
      ".env*.local",
    ]) {
      expect(gitIgnoreLines).toContain(requiredGitPattern);
    }
  });

  it("configures strict TypeScript paths and pinned SDK 58 + Reanimated v4 package dependencies", () => {
    const tsconfigPath = path.join(MOBILE_ROOT, "tsconfig.json");
    const tsconfig = JSON.parse(fs.readFileSync(tsconfigPath, "utf8")) as {
      extends?: string;
      compilerOptions?: {
        strict?: boolean;
        paths?: Record<string, string[]>;
      };
    };

    expect(tsconfig.extends).toBe("expo/tsconfig.base");
    expect(tsconfig.compilerOptions?.strict).toBe(true);
    expect(tsconfig.compilerOptions?.paths?.["@/*"]).toEqual(["./src/*"]);

    const pkgPath = path.join(MOBILE_ROOT, "package.json");
    const pkg = JSON.parse(fs.readFileSync(pkgPath, "utf8")) as {
      main?: string;
      scripts?: Record<string, string>;
      dependencies?: Record<string, string>;
    };

    expect(pkg.main).toBe("expo-router/entry");
    expect(pkg.scripts?.["export:web"]).toBe("expo export --platform web --clear");
    expect(pkg.dependencies?.expo).toMatch(/^~?58\./);
    expect(pkg.dependencies?.["react-native"]).toMatch(/^0\.88\./);
    expect(pkg.dependencies?.["react-native-reanimated"]).toMatch(/^~?4\./);
    expect(pkg.dependencies?.["react-native-worklets"]).toBeTruthy();
    expect(pkg.dependencies?.["react-native-web"]).toMatch(/^\^?~?0\.21\./);
    expect(pkg.dependencies?.["@gorhom/bottom-sheet"]).toMatch(/^\^5\./);
    expect(pkg.dependencies?.["@shopify/flash-list"]).toMatch(/^[~^]?2/);
    expect(pkg.dependencies?.zod).toBeUndefined();
    expect(pkg.dependencies?.["query-string"]).toBe("^7.1.3");
    expect(pkg.dependencies?.["@tanstack/query-sync-storage-persister"]).toBeUndefined();
  });

  it("ensures every testID referenced in Maestro 05-forensic-agent-hitl.yaml exists in mobile/src or mobile/app", () => {
    const flowPath = path.join(MOBILE_ROOT, ".maestro", "05-forensic-agent-hitl.yaml");
    expect(fs.existsSync(flowPath)).toBe(true);
    const flowYaml = fs.readFileSync(flowPath, "utf8");
    const ids = Array.from(flowYaml.matchAll(/\bid:\s*"([^"]+)"/g), (m) => m[1] as string);
    expect(ids.length).toBeGreaterThanOrEqual(10);

    const srcChunks: string[] = [];
    const walk = (dir: string) => {
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) walk(full);
        else if (entry.name.endsWith(".ts") || entry.name.endsWith(".tsx")) {
          srcChunks.push(fs.readFileSync(full, "utf8"));
        }
      }
    };
    walk(path.join(MOBILE_ROOT, "src"));
    walk(path.join(MOBILE_ROOT, "app"));
    const allSrc = srcChunks.join("\n");

    const missingIds = Array.from(new Set(ids)).filter((id) => !allSrc.includes(id));
    expect(missingIds).toEqual([]);
  });
});
