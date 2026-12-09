// @vitest-environment jsdom
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import RegisterPage from "@/app/auth/register/page";
import { AppShell } from "@/components/layout/AppShell";

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => ({ get: () => null, toString: () => "" }),
}));

vi.mock("@/components/providers/app-providers", () => ({
  useAppState: () => ({
    statementScope: "CONSOLIDATED",
    setStatementScope: vi.fn(),
    periodType: "QUARTER",
    setPeriodType: vi.fn(),
    periodEndDate: "2026-03-31",
    setPeriodEndDate: vi.fn(),
    availableDates: ["2026-03-31"],
    publishedAt: "2026-04-25T08:00:00Z",
    freshness: null,
    snapshotId: "snap_test",
    cacheSnapshotKey: "snap_test",
    hasSeparateData: true,
    closeSourceDrawer: vi.fn(),
    setCommandOpen: vi.fn(),
    themePreference: "light",
    resolvedTheme: "light",
    setThemePreference: vi.fn(),
  }),
}));

vi.mock("@/components/providers/overlay-context", () => ({
  useForensicDrawerActions: () => ({ closeForensicDrawer: vi.fn() }),
  useOverlayState: () => ({
    commandOpen: false,
    forensicDrawer: { open: false, ticker: "" },
    closeForensicDrawer: vi.fn(),
  }),
}));

vi.mock("@/hooks/use-finintel-queries", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/use-finintel-queries")>();
  return {
    ...actual,
    useAllIssuers: () => ({ data: [], isLoading: false }),
    useRatioLineage: () => ({ data: null, isLoading: false, isError: false }),
    useMetaDictionary: () => ({ data: null, isLoading: false }),
  };
});

vi.mock("@/hooks/use-prefetch", () => ({
  useFinintelPrefetch: () => ({ prefetchNavRoute: vi.fn() }),
}));

describe("Group C Remediation: C1, C4, C11, D1", () => {
  afterEach(() => {
    cleanup();
  });

  it("configures beforeFiles rewrites for /privacy and /account-deletion and validates FININTEL_API_ORIGIN", async () => {
    const nextConfigMod = (await import("../../next.config")) as {
      default: {
        rewrites?: () => Promise<
          | { source: string; destination: string }[]
          | {
              beforeFiles?: { source: string; destination: string }[];
              afterFiles?: { source: string; destination: string }[];
            }
        >;
      };
      resolveApiOrigin?: (
        env?: NodeJS.ProcessEnv,
        warn?: (msg: string) => void,
      ) => string;
    };

    expect(typeof nextConfigMod.resolveApiOrigin).toBe("function");
    const resolveApiOrigin = nextConfigMod.resolveApiOrigin!;

    expect(
      resolveApiOrigin({
        NODE_ENV: "production",
        FININTEL_API_ORIGIN: "https://api.finintel.vn///",
      }),
    ).toBe("https://api.finintel.vn");

    const warnSpy = vi.fn();
    expect(
      resolveApiOrigin({ NODE_ENV: "production", VERCEL: "1" }, warnSpy),
    ).toBe("http://127.0.0.1:8000");
    expect(warnSpy).toHaveBeenCalledTimes(1);

    const rewrites = await nextConfigMod.default.rewrites!();
    expect(Array.isArray(rewrites)).toBe(false);
    const phased = rewrites as {
      beforeFiles?: { source: string; destination: string }[];
      afterFiles?: { source: string; destination: string }[];
    };
    expect(phased.beforeFiles).toEqual([
      { source: "/privacy", destination: "/privacy.html" },
      { source: "/account-deletion", destination: "/account-deletion.html" },
    ]);
    expect(phased.afterFiles?.[0]?.source).toBe("/api/:path*");
  });

  it("uses .html-safe internal cross-links in public HTML and renders plain <a> legal links in AppShell footer and RegisterPage", () => {
    const root = path.resolve(__dirname, "../..");
    const privacyHtml = fs.readFileSync(
      path.join(root, "public/privacy.html"),
      "utf8",
    );
    const deletionHtml = fs.readFileSync(
      path.join(root, "public/account-deletion.html"),
      "utf8",
    );

    expect(privacyHtml).toContain('href="/privacy.html"');
    expect(privacyHtml).toContain('href="/account-deletion.html"');
    expect(privacyHtml).not.toContain('href="/privacy"');
    expect(privacyHtml).not.toContain('href="/account-deletion"');

    expect(deletionHtml).toContain('href="/privacy.html"');
    expect(deletionHtml).toContain('href="/account-deletion.html"');
    expect(deletionHtml).not.toContain('href="/privacy"');
    expect(deletionHtml).not.toContain('href="/account-deletion"');

    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, enabled: false } },
    });
    const { container: shellContainer } = render(
      <QueryClientProvider client={qc}>
        <AppShell>
          <div>Nội dung</div>
        </AppShell>
      </QueryClientProvider>,
    );
    const footer = shellContainer.querySelector("footer");
    expect(footer?.querySelector('a[href="/privacy"]')).not.toBeNull();
    expect(footer?.querySelector('a[href="/account-deletion"]')).not.toBeNull();

    const { container: regContainer } = render(<RegisterPage />);
    expect(regContainer.querySelector('a[href="/privacy"]')).not.toBeNull();
    expect(
      regContainer.querySelector('a[href="/account-deletion"]'),
    ).not.toBeNull();
  });

  it("deterministically validates and syncs .well-known Universal/App Links from env without fake credentials", async () => {
    const root = path.resolve(__dirname, "../..");
    const scriptSpec = ["../..", "scripts", "sync-well-known.mjs"].join("/");
    const mod = (await import(scriptSpec)) as {
      syncWellKnownFiles: (opts?: {
        env?: Record<string, string | undefined>;
        wellKnownDir?: string;
        requireProduction?: boolean;
      }) => {
        wroteAasa: boolean;
        wroteAssetLinks: boolean;
        teamId: string;
        fingerprints: string[];
      };
    };

    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "finintel-wk-"));
    try {
      fs.copyFileSync(
        path.join(root, "public/.well-known/apple-app-site-association"),
        path.join(tmpDir, "apple-app-site-association"),
      );
      fs.copyFileSync(
        path.join(root, "public/.well-known/assetlinks.json"),
        path.join(tmpDir, "assetlinks.json"),
      );

      // Unset env: must NOT mutate files and must preserve placeholders
      const noopRes = mod.syncWellKnownFiles({ env: {}, wellKnownDir: tmpDir });
      expect(noopRes.wroteAasa).toBe(false);
      expect(noopRes.wroteAssetLinks).toBe(false);
      expect(noopRes.teamId).toBe("TEAM_ID_PENDING");

      // --require-production must fail when placeholders remain
      expect(() =>
        mod.syncWellKnownFiles({
          env: {},
          wellKnownDir: tmpDir,
          requireProduction: true,
        }),
      ).toThrow(/FININTEL_IOS_TEAM_ID|TEAM_ID_PENDING/i);

      // Invalid Team ID or zero SHA-256 must fail
      expect(() =>
        mod.syncWellKnownFiles({
          env: { FININTEL_IOS_TEAM_ID: "bad-id" },
          wellKnownDir: tmpDir,
        }),
      ).toThrow(/10/i);
      expect(() =>
        mod.syncWellKnownFiles({
          env: {
            FININTEL_ANDROID_CERT_SHA256:
              "00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00",
          },
          wellKnownDir: tmpDir,
        }),
      ).toThrow(/placeholder|00:00/i);

      // Valid env: deterministic injection + production check passes
      const testSha =
        "aa:bb:cc:dd:ee:ff:11:22:33:44:55:66:77:88:99:aa:bb:cc:dd:ee:ff:11:22:33:44:55:66:77:88:99:aa:bb";
      const prodRes = mod.syncWellKnownFiles({
        env: {
          FININTEL_IOS_TEAM_ID: "A1B2C3D4E5",
          FININTEL_ANDROID_CERT_SHA256: testSha,
        },
        wellKnownDir: tmpDir,
        requireProduction: true,
      });
      expect(prodRes.wroteAasa).toBe(true);
      expect(prodRes.wroteAssetLinks).toBe(true);

      const aasa = JSON.parse(
        fs.readFileSync(path.join(tmpDir, "apple-app-site-association"), "utf8"),
      ) as {
        applinks: {
          details: { appID: string; appIDs: string[]; paths: string[] }[];
        };
      };
      expect(aasa.applinks.details[0]?.appID).toBe(
        "A1B2C3D4E5.vn.finintel.mobile",
      );
      expect(aasa.applinks.details[0]?.paths).toEqual([
        "/companies/*",
        "/auth/reset-password*",
        "/alerts*",
        "/investigations*",
      ]);
      expect(aasa.applinks.details[0]?.paths).not.toContain("/*");

      const assetlinks = JSON.parse(
        fs.readFileSync(path.join(tmpDir, "assetlinks.json"), "utf8"),
      ) as { target: { sha256_cert_fingerprints: string[] } }[];
      expect(assetlinks[0]?.target.sha256_cert_fingerprints).toEqual([
        testSha.toUpperCase(),
      ]);
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });
});
