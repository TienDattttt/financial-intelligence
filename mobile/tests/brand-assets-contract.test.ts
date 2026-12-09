import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import type { ConfigContext, ExpoConfig } from "expo/config";

const MOBILE_ROOT = path.resolve(__dirname, "..");

const EXPO_TEMPLATE_SHA256 = new Set<string>([
  "74c64047eb557b1341bba7a2831eedde9ddb705e6451a9ad9f5552bf558f13de", // icon.png Expo wireframe
  "5f4c0a732b6325bf4071d9124d2ae67e037cb24fcc9c482ef82bea742109a3b8", // adaptive-icon.png & splash-icon.png Expo wireframe
  "24272cdaeff82cc5facdaccd982a6f05b60c4504704bbf94c19a6388659880bb", // favicon.png Expo wireframe
]);

function readPngHeader(filePath: string) {
  const buf = fs.readFileSync(filePath);
  expect(
    buf.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10])),
  ).toBe(true);
  expect(buf.subarray(12, 16).toString("ascii")).toBe("IHDR");
  const width = buf.readUInt32BE(16);
  const height = buf.readUInt32BE(20);
  const bitDepth = buf.readUInt8(24);
  const colorType = buf.readUInt8(25);
  const sha256 = crypto.createHash("sha256").update(buf).digest("hex");
  return { width, height, bitDepth, colorType, sha256, byteLength: buf.length };
}

describe("FinIntel Mobile brand PNG assets contract (D2)", () => {
  it("replaces all 4 Expo wireframe placeholders with crisp, distinct, spec-sized PNGs and navy adaptive background", () => {
    const icon = readPngHeader(path.join(MOBILE_ROOT, "assets", "icon.png"));
    const adaptive = readPngHeader(
      path.join(MOBILE_ROOT, "assets", "adaptive-icon.png"),
    );
    const splash = readPngHeader(
      path.join(MOBILE_ROOT, "assets", "splash-icon.png"),
    );
    const favicon = readPngHeader(
      path.join(MOBILE_ROOT, "assets", "favicon.png"),
    );

    expect(icon).toMatchObject({
      width: 1024,
      height: 1024,
      bitDepth: 8,
      colorType: 2,
    });
    expect(adaptive).toMatchObject({
      width: 1024,
      height: 1024,
      bitDepth: 8,
      colorType: 6,
    });
    expect(splash).toMatchObject({
      width: 1024,
      height: 1024,
      bitDepth: 8,
      colorType: 6,
    });
    expect(favicon).toMatchObject({
      width: 48,
      height: 48,
      bitDepth: 8,
      colorType: 6,
    });

    for (const asset of [icon, adaptive, splash, favicon]) {
      expect(EXPO_TEMPLATE_SHA256.has(asset.sha256)).toBe(false);
    }
    expect(adaptive.sha256).not.toBe(splash.sha256);
    expect(icon.sha256).not.toBe(adaptive.sha256);

    const loaded = jest.requireActual(path.join(MOBILE_ROOT, "app.config.ts")) as {
      default: (ctx: ConfigContext) => ExpoConfig;
    };
    const cfg = loaded.default({
      config: {} as ExpoConfig,
      projectRoot: MOBILE_ROOT,
      staticConfigPath: null,
      packageJsonPath: path.join(MOBILE_ROOT, "package.json"),
    });
    expect(cfg.android?.adaptiveIcon?.backgroundColor?.toLowerCase()).toBe(
      "#163a5f",
    );
  });

  it("passes deterministic regeneration check and release-readiness CI check", () => {
    expect(() =>
      execFileSync(
        process.execPath,
        [path.join(MOBILE_ROOT, "scripts", "generate-brand-assets.mjs"), "--check"],
        {
          cwd: MOBILE_ROOT,
          stdio: "pipe",
        },
      ),
    ).not.toThrow();
    expect(() =>
      execFileSync(
        process.execPath,
        [path.join(MOBILE_ROOT, "scripts", "verify-release-readiness.mjs"), "--ci"],
        {
          cwd: MOBILE_ROOT,
          stdio: "pipe",
        },
      ),
    ).not.toThrow();
  });
});
