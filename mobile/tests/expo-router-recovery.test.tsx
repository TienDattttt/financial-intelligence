import fs from "node:fs";
import path from "node:path";
import React from "react";
import { Linking } from "react-native";
import { fireEvent, render } from "@testing-library/react-native";

import NotFoundRoute from "../app/+not-found";
import { redirectSystemPath } from "../app/+native-intent";
import { NotFoundScreen } from "@/screens/system/not-found-screen";
import {
  DEFAULT_ROUTE_ERROR_MESSAGE_VI,
  RouteErrorBoundary,
} from "@/screens/system/route-error-boundary";
import { ThemeProvider } from "@/theme/theme-context";

const MOBILE_ROOT = path.resolve(__dirname, "..");

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
};

const mockUseRouter = jest.fn(() => mockRouter);

jest.mock("expo-router", () => ({
  useRouter: () => mockUseRouter(),
}));

describe("Expo Router Recovery & Deep-Link Hardening", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockUseRouter.mockImplementation(() => mockRouter);
    mockRouter.canGoBack.mockReturnValue(true);
    mockRouter.replace.mockImplementation(() => undefined);
  });

  describe("redirectSystemPath", () => {
    it("normalizes /company and /auth routes while preserving valid query strings", () => {
      expect(redirectSystemPath({ path: "/company/FPT?tab=ratios" })).toBe(
        "/companies/FPT?tab=ratios",
      );
      expect(redirectSystemPath({ path: "/company" })).toBe("/companies");
      expect(redirectSystemPath({ path: "/auth/reset-password?token=x" })).toBe(
        "/reset-password?token=x",
      );
      expect(redirectSystemPath({ path: "/auth/login?next=%2Falerts" })).toBe(
        "/login?next=%2Falerts",
      );
      expect(redirectSystemPath({ path: "/auth/register" })).toBe("/register");
      expect(redirectSystemPath({ path: "finintel://company/VCB?tab=overview" })).toBe(
        "/companies/VCB?tab=overview",
      );
      expect(
        redirectSystemPath({
          path: "https://app.finintel.vn/auth/reset-password?token=abc%2B123",
        }),
      ).toBe("/reset-password?token=abc%2B123");
      expect(
        redirectSystemPath({ path: "https://app.finintel.vn/companies/FPT" }),
      ).toBe("/companies/FPT");
    });

    it("enforces EXPO_PUBLIC_WEB_DOMAIN host allowlist on http(s) URLs", () => {
      expect(redirectSystemPath({ path: "https://evil.com/companies/FPT" })).toBe("/");
      expect(redirectSystemPath({ path: "http://attacker.local/auth/login" })).toBe("/");

      const prevDomain = process.env.EXPO_PUBLIC_WEB_DOMAIN;
      process.env.EXPO_PUBLIC_WEB_DOMAIN = "https://staging.finintel.vn:8443/app";
      try {
        expect(
          redirectSystemPath({ path: "https://staging.finintel.vn/companies/FPT" }),
        ).toBe("/companies/FPT");
        expect(
          redirectSystemPath({ path: "https://app.finintel.vn/companies/FPT" }),
        ).toBe("/");
      } finally {
        if (prevDomain === undefined) {
          delete process.env.EXPO_PUBLIC_WEB_DOMAIN;
        } else {
          process.env.EXPO_PUBLIC_WEB_DOMAIN = prevDomain;
        }
      }
    });

    it("accepts finintel.vercel.app and finintel-web.vercel.app by default when EXPO_PUBLIC_WEB_DOMAIN is unset, plus EXPO_PUBLIC_ADDITIONAL_WEB_DOMAINS", () => {
      const prevDomain = process.env.EXPO_PUBLIC_WEB_DOMAIN;
      const prevAdditional = process.env.EXPO_PUBLIC_ADDITIONAL_WEB_DOMAINS;
      delete process.env.EXPO_PUBLIC_WEB_DOMAIN;
      delete process.env.EXPO_PUBLIC_ADDITIONAL_WEB_DOMAINS;
      try {
        expect(
          redirectSystemPath({
            path: "https://finintel.vercel.app/auth/reset-password?token=xyz",
          }),
        ).toBe("/reset-password?token=xyz");
        expect(
          redirectSystemPath({
            path: "https://finintel-web.vercel.app/companies/HPG",
          }),
        ).toBe("/companies/HPG");

        process.env.EXPO_PUBLIC_WEB_DOMAIN = "app.finintel.vn";
        process.env.EXPO_PUBLIC_ADDITIONAL_WEB_DOMAINS =
          "finintel.vercel.app, https://staging.finintel.vn:8443/app";
        expect(
          redirectSystemPath({ path: "https://finintel.vercel.app/alerts" }),
        ).toBe("/alerts");
        expect(
          redirectSystemPath({
            path: "https://staging.finintel.vn/companies/DGC",
          }),
        ).toBe("/companies/DGC");
      } finally {
        if (prevDomain === undefined) {
          delete process.env.EXPO_PUBLIC_WEB_DOMAIN;
        } else {
          process.env.EXPO_PUBLIC_WEB_DOMAIN = prevDomain;
        }
        if (prevAdditional === undefined) {
          delete process.env.EXPO_PUBLIC_ADDITIONAL_WEB_DOMAINS;
        } else {
          process.env.EXPO_PUBLIC_ADDITIONAL_WEB_DOMAINS = prevAdditional;
        }
      }
    });

    it("collapses repeated slashes cleanly", () => {
      expect(redirectSystemPath({ path: "//companies/FPT" })).toBe("/companies/FPT");
      expect(redirectSystemPath({ path: "///companies///FPT///" })).toBe("/companies/FPT");
      expect(redirectSystemPath({ path: "finintel:////companies//FPT?tab=ratios" })).toBe(
        "/companies/FPT?tab=ratios",
      );
      expect(redirectSystemPath({ path: "https://app.finintel.vn//companies/FPT" })).toBe(
        "/companies/FPT",
      );
      expect(redirectSystemPath({ path: "///" })).toBe("/");
    });

    it("rejects disallowed protocols and query URI-scheme injections to /", () => {
      expect(redirectSystemPath({ path: "javascript:alert(1)" })).toBe("/");
      expect(redirectSystemPath({ path: "JAVASCRIPT:alert(1)" })).toBe("/");
      expect(
        redirectSystemPath({ path: "data:text/html,<script>alert(1)</script>" }),
      ).toBe("/");
      expect(redirectSystemPath({ path: "vbscript:msgbox(1)" })).toBe("/");
      expect(redirectSystemPath({ path: "file:///etc/passwd" })).toBe("/");
      expect(redirectSystemPath({ path: "ftp://example.com/companies/FPT" })).toBe("/");
      expect(redirectSystemPath({ path: "intent://scan/#Intent" })).toBe("/");
      expect(
        redirectSystemPath({ path: "/companies/FPT?next=javascript:alert(1)" }),
      ).toBe("/");
      expect(
        redirectSystemPath({ path: "/companies/FPT?next=javascript%253Aalert(1)" }),
      ).toBe("/");
      expect(
        redirectSystemPath({ path: "/companies/FPT?redirect=https://evil.com" }),
      ).toBe("/");
      expect(
        redirectSystemPath({ path: "/companies/FPT?payload=data:text/html,hi" }),
      ).toBe("/");
    });

    it("handles malformed URI, invalid percent-encoding, and double-encoded traversal safely to /", () => {
      expect(redirectSystemPath({ path: "/companies/%E0%A4%A" })).toBe("/");
      expect(redirectSystemPath({ path: "/companies/FPT%ZZ?tab=ratios" })).toBe("/");
      expect(redirectSystemPath({ path: "/companies/FPT?token=%E0%A4%A" })).toBe("/");
      expect(redirectSystemPath({ path: "https://[::1" })).toBe("/");
      expect(redirectSystemPath({ path: "/companies/%2e%2e/admin" })).toBe("/");
      expect(redirectSystemPath({ path: "/companies/%252e%252e/ops/qa" })).toBe("/");
      expect(
        redirectSystemPath({
          path: "https://app.finintel.vn/companies/%252e%252e/ops/qa",
        }),
      ).toBe("/");
      expect(redirectSystemPath({ path: "" })).toBe("/");
      expect(redirectSystemPath({ path: "   " })).toBe("/");
    });
  });

  describe("NotFoundScreen & NotFoundRoute", () => {
    it("renders Vietnamese 404 screen and navigates home or back", async () => {
      const screen = await render(
        <ThemeProvider initialPreference="light">
          <NotFoundScreen />
        </ThemeProvider>,
      );

      expect(screen.getByTestId("route-not-found-screen")).toBeTruthy();
      expect(screen.getByText("Không tìm thấy trang")).toBeTruthy();

      await fireEvent.press(screen.getByTestId("route-not-found-home-btn"));
      expect(mockRouter.replace).toHaveBeenCalledWith("/");

      await fireEvent.press(screen.getByTestId("route-not-found-back-btn"));
      expect(mockRouter.back).toHaveBeenCalledTimes(1);
      await screen.unmount();
    });

    it("hides back button when router cannot go back and renders via +not-found route", async () => {
      mockRouter.canGoBack.mockReturnValue(false);

      const screen = await render(
        <ThemeProvider initialPreference="dark">
          <NotFoundRoute />
        </ThemeProvider>,
      );

      expect(screen.getByTestId("route-not-found-screen")).toBeTruthy();
      expect(screen.queryByTestId("route-not-found-back-btn")).toBeNull();
      await screen.unmount();
    });
  });

  describe("RouteErrorBoundary", () => {
    it("renders cleanly without ThemeProvider and handles retry + home CTA with or without router context", async () => {
      const openUrlSpy = jest
        .spyOn(Linking, "openURL")
        .mockResolvedValueOnce(undefined)
        .mockResolvedValueOnce(undefined);
      const retry = jest.fn(async () => undefined);

      try {
        const screen = await render(
          <RouteErrorBoundary error={new Error("")} retry={retry} />,
        );

        expect(screen.getByTestId("route-error-boundary")).toBeTruthy();
        expect(screen.getByText(DEFAULT_ROUTE_ERROR_MESSAGE_VI)).toBeTruthy();

        await fireEvent.press(screen.getByTestId("route-error-retry-btn"));
        expect(retry).toHaveBeenCalledTimes(1);

        await fireEvent.press(screen.getByTestId("route-error-home-btn"));
        expect(mockRouter.replace).toHaveBeenCalledWith("/");

        mockRouter.replace.mockImplementationOnce(() => {
          throw new Error("Navigation container unmounted");
        });
        await expect(
          fireEvent.press(screen.getByTestId("route-error-home-btn")),
        ).resolves.toBeUndefined();
        expect(openUrlSpy).toHaveBeenCalledWith("finintel://");
        await screen.unmount();

        // Simulate router context missing completely (useRouter throws during render)
        mockUseRouter.mockImplementation(() => {
          throw new Error("Missing navigation context");
        });
        const consoleErrorSpy = jest
          .spyOn(console, "error")
          .mockImplementation(() => undefined);
        try {
          const detachedScreen = await render(
            <RouteErrorBoundary error={new Error("Runtime crash")} retry={retry} />,
          );
          expect(detachedScreen.getByTestId("route-error-boundary")).toBeTruthy();
          await fireEvent.press(detachedScreen.getByTestId("route-error-home-btn"));
          expect(openUrlSpy).toHaveBeenLastCalledWith("finintel://");
          await detachedScreen.unmount();
        } finally {
          consoleErrorSpy.mockRestore();
        }
      } finally {
        openUrlSpy.mockRestore();
      }
    });

    it("always displays safe Vietnamese copy and never exposes raw English JS, SQLite, token, or path errors", async () => {
      const retry = jest.fn(async () => undefined);
      const sensitiveErrors = [
        "Cannot read properties of undefined (reading 'ticker')",
        "PRAGMA key = 'super-secret'",
        "ExponentPushToken[xxxxxxxxxxxxxxxxxxxxxx]",
        "https://admin:hunter2@db.internal:5432/finintel",
        "SELECT * FROM finintel_users WHERE id = 1",
        "C:\\Users\\dat\\project\\mobile\\src\\screens\\overview.tsx failed",
        "/Users/dev/project/mobile/app/_layout.tsx:42",
        "Authorization Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9 failed",
      ];

      for (const rawMsg of sensitiveErrors) {
        const screen = await render(
          <RouteErrorBoundary error={new Error(rawMsg)} retry={retry} />,
        );
        const messageText = String(
          screen.getByTestId("route-error-boundary-message").props.children,
        );
        expect(messageText).toBe(DEFAULT_ROUTE_ERROR_MESSAGE_VI);
        expect(messageText).not.toContain(rawMsg);
        await screen.unmount();
      }
    });
  });

  describe("Structural & Constraint Guards", () => {
    it("registers ErrorBoundary and +not-found in app/_layout.tsx with zero hex colors", () => {
      const layoutSrc = fs.readFileSync(
        path.join(MOBILE_ROOT, "app", "_layout.tsx"),
        "utf8",
      );
      expect(layoutSrc).toContain("export function ErrorBoundary");
      expect(layoutSrc).toContain('<Stack.Screen name="+not-found"');

      const ownedFiles = [
        "src/screens/system/not-found-screen.tsx",
        "src/screens/system/route-error-boundary.tsx",
        "app/+not-found.tsx",
        "app/_layout.tsx",
        "app/+native-intent.tsx",
      ];
      const hexRegex = /#[0-9a-fA-F]{3,8}\b/;
      for (const relPath of ownedFiles) {
        const fullPath = path.join(MOBILE_ROOT, relPath);
        expect(fs.existsSync(fullPath)).toBe(true);
        const content = fs.readFileSync(fullPath, "utf8");
        expect(content.split(/\r?\n/).length).toBeLessThanOrEqual(1000);
        expect(content).not.toMatch(hexRegex);
      }
    });
  });
});
