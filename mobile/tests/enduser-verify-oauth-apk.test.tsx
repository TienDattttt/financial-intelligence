import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import React from "react";
import { Linking } from "react-native";
import { fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { resetApiClientForTests } from "@/api/client";
import { SessionProvider } from "@/auth/session-provider";
import {
  AUTH_SESSION_STORAGE_KEY,
  resetTokenStorageForTests,
} from "@/auth/token-storage";
import { resetGuestWatchlistStoreForTests } from "@/cache/guest-watchlist-store";
import { resetSqlitePersisterForTests } from "@/cache/sqlite-persister";
import { formatAuditActionLabelVi } from "@/compliance/audit-labels";
import { ToastProvider } from "@/components";
import { GoogleCallbackScreen } from "@/screens/auth/google-callback-screen";
import { LoginScreen } from "@/screens/auth/login-screen";
import { VerifyEmailScreen } from "@/screens/auth/verify-email-screen";
import { ProfileIdentityCard } from "@/screens/profile/profile-parts";
import { ThemeProvider } from "@/theme/theme-context";
import type { components } from "@/types/api.generated";
import { redirectSystemPath } from "../app/+native-intent";

type UserProfileResponse = components["schemas"]["UserProfileResponse"];

const MOBILE_ROOT = path.resolve(__dirname, "..");

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
};
let mockLocalSearchParams: Record<string, string | string[] | undefined> = {};

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  useLocalSearchParams: () => mockLocalSearchParams,
  usePathname: () => "/",
}));

const mockSecureStore = new Map<string, string>();

jest.mock("expo-secure-store", () => ({
  AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY: 6,
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 5,
  getItemAsync: jest.fn(async (key: string) => mockSecureStore.get(key) ?? null),
  setItemAsync: jest.fn(async (key: string, value: string) => {
    mockSecureStore.set(key, value);
  }),
  deleteItemAsync: jest.fn(async (key: string) => {
    mockSecureStore.delete(key);
  }),
  isAvailableAsync: jest.fn(async () => true),
}));

jest.mock("expo-haptics", () => ({
  ImpactFeedbackStyle: { Light: "light", Medium: "medium", Heavy: "heavy" },
  NotificationFeedbackType: { Success: "success", Warning: "warning", Error: "error" },
  selectionAsync: jest.fn(async () => undefined),
  impactAsync: jest.fn(async () => undefined),
  notificationAsync: jest.fn(async () => undefined),
}));

jest.mock("expo-sqlite", () => ({
  openDatabaseAsync: jest.fn(async () => ({
    execAsync: jest.fn(async () => undefined),
    runAsync: jest.fn(async () => ({ changes: 1, lastInsertRowId: 1 })),
    getFirstAsync: jest.fn(async () => null),
    getAllAsync: jest.fn(async () => []),
  })),
}));

function makeJsonResponse(data: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ "Content-Type": "application/json" }),
    json: async () => data,
    text: async () => JSON.stringify(data),
  } as unknown as Response;
}

async function renderMobileTree(ui: React.ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return await render(
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <ToastProvider>
          <SessionProvider queryClient={queryClient}>{ui}</SessionProvider>
        </ToastProvider>
      </ThemeProvider>
    </QueryClientProvider>,
  );
}

function buildProfile(emailVerified: boolean): UserProfileResponse {
  return {
    user_id: "00000000-0000-0000-0000-000000000099",
    email: "apk.investor@finintel.vn",
    display_name: "Phạm Minh APK",
    role: "USER",
    email_verified: emailVerified,
    email_verified_at: emailVerified ? "2026-12-09T10:00:00Z" : null,
    consents: [
      {
        purpose: "ACCOUNT_CORE",
        policy_version: "2026.01",
        granted: true,
        active: true,
        recorded_at: "2026-12-01T00:00:00Z",
        withdrawn_at: null,
      },
    ],
    active_sessions_count: 1,
    created_at: "2026-12-01T00:00:00Z",
  };
}

describe("Mobile standalone APK, Email Verification & Google OAuth PKCE deep-link", () => {
  beforeEach(() => {
    mockRouter.push.mockReset();
    mockRouter.replace.mockReset();
    mockLocalSearchParams = {};
    mockSecureStore.clear();
    resetApiClientForTests();
    resetTokenStorageForTests();
    resetGuestWatchlistStoreForTests();
    resetSqlitePersisterForTests();
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it("declares standalone Android APK buildType in eas.json and passes verify-release-readiness --apk", () => {
    const easRaw = fs.readFileSync(path.join(MOBILE_ROOT, "eas.json"), "utf8");
    const eas = JSON.parse(easRaw) as {
      build?: Record<
        string,
        {
          distribution?: string;
          android?: { buildType?: string };
          env?: Record<string, string>;
        }
      >;
    };

    expect(eas.build?.apk).toMatchObject({
      distribution: "internal",
      android: { buildType: "apk" },
      env: {
        EXPO_PUBLIC_API_BASE_URL: "https://api.finintel.vn",
        EXPO_PUBLIC_WEB_DOMAIN: "app.finintel.vn",
      },
    });
    expect(eas.build?.preview?.android?.buildType).toBe("apk");

    const scriptOut = execFileSync(
      process.execPath,
      [path.join(MOBILE_ROOT, "scripts", "verify-release-readiness.mjs"), "--apk"],
      { cwd: MOBILE_ROOT, encoding: "utf8" },
    );
    expect(scriptOut).toContain("PASSED (apk mode)");
  });

  it("normalizes /auth/verify-email and finintel://auth/google-callback deep links and audit labels", () => {
    expect(
      redirectSystemPath({
        path: "https://app.finintel.vn/auth/verify-email?token=tok_abc_123",
      }),
    ).toBe("/verify-email?token=tok_abc_123");

    expect(
      redirectSystemPath({
        path: "https://app.finintel.vn/verify-email?token=tok_abc_123",
      }),
    ).toBe("/verify-email?token=tok_abc_123");

    expect(
      redirectSystemPath({
        path: "finintel://auth/google-callback?ticket=tkt_single_use_99",
      }),
    ).toBe("/google-callback?ticket=tkt_single_use_99");

    expect(formatAuditActionLabelVi("AUTH_EMAIL_VERIFICATION_REQUESTED")).toBe(
      "Yêu cầu gửi email xác thực",
    );
    expect(formatAuditActionLabelVi("AUTH_GOOGLE_LOGIN_SUCCESS")).toBe(
      "Đăng nhập bằng tài khoản Google",
    );
    expect(formatAuditActionLabelVi("AUTH_MOBILE_GOOGLE_EXCHANGE_SUCCESS")).toBe(
      "Đăng nhập di động bằng Google",
    );
  });

  it("shows email verification badge/action on ProfileIdentityCard and auto-confirms on VerifyEmailScreen", async () => {
    let verifyRequests = 0;
    let confirmedToken = "";

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v3/auth/verify-email/request")) {
        verifyRequests += 1;
        return makeJsonResponse({
          status: "OK",
          message: "Đã gửi hướng dẫn xác thực địa chỉ email.",
        });
      }
      if (url.endsWith("/api/v3/auth/verify-email/confirm")) {
        const parsed = JSON.parse(String(init?.body ?? "{}")) as { token?: string };
        confirmedToken = parsed.token ?? "";
        return makeJsonResponse({
          status: "OK",
          email_verified: true,
          email_verified_at: "2026-12-09T10:15:00Z",
        });
      }
      return makeJsonResponse({});
    }) as unknown as typeof fetch;

    const unverifiedView = await renderMobileTree(
      <ProfileIdentityCard profile={buildProfile(false)} />,
    );
    expect(await unverifiedView.findByText("Chưa xác thực")).toBeTruthy();

    await fireEvent.press(unverifiedView.getByTestId("s24-request-verify-email-btn"));
    await waitFor(() => {
      expect(verifyRequests).toBe(1);
    });

    await fireEvent.press(unverifiedView.getByTestId("s24-open-verify-email-btn"));
    expect(mockRouter.push).toHaveBeenCalledWith("/(auth)/verify-email");
    await unverifiedView.unmount();

    const verifiedView = await renderMobileTree(
      <ProfileIdentityCard profile={buildProfile(true)} />,
    );
    expect(await verifiedView.findByText("Đã xác thực")).toBeTruthy();
    expect(verifiedView.queryByTestId("s24-request-verify-email-btn")).toBeNull();
    await verifiedView.unmount();

    mockLocalSearchParams = { token: "mobile_hmac_verify_token_123456" };
    const screenView = await renderMobileTree(<VerifyEmailScreen />);
    await waitFor(() => {
      expect(confirmedToken).toBe("mobile_hmac_verify_token_123456");
    });
    expect(
      await screenView.findByText(/Địa chỉ email của bạn đã được xác thực thành công/i),
    ).toBeTruthy();
  });

  it("opens backend Google OAuth start URL and exchanges single-use mobile ticket into SecureStore", async () => {
    const openUrlSpy = jest
      .spyOn(Linking, "openURL")
      .mockResolvedValueOnce(undefined as never);

    let exchangedTicket = "";
    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v3/auth/google/status")) {
        return makeJsonResponse({ enabled: true });
      }
      if (url.endsWith("/api/v3/auth/google/mobile-exchange")) {
        const parsed = JSON.parse(String(init?.body ?? "{}")) as { ticket?: string };
        exchangedTicket = parsed.ticket ?? "";
        return makeJsonResponse({
          session_token: "mob_google_bearer_token_abcdef123456",
          token_type: "Bearer",
          expires_at: "2026-12-16T10:00:00Z",
          max_expires_at: "2027-01-08T10:00:00Z",
          device_label: "Android APK",
          user: buildProfile(true),
        });
      }
      return makeJsonResponse({});
    }) as unknown as typeof fetch;

    const loginView = await renderMobileTree(<LoginScreen />);
    const googleBtn = await loginView.findByTestId("google-oauth-btn");
    await fireEvent.press(googleBtn);

    await waitFor(() => {
      expect(openUrlSpy).toHaveBeenCalledTimes(1);
    });
    expect(openUrlSpy.mock.calls[0]?.[0]).toContain(
      "/api/v3/auth/google/start?platform=mobile",
    );
    await loginView.unmount();

    mockLocalSearchParams = { ticket: "single_use_mobile_ticket_987654321" };
    await renderMobileTree(<GoogleCallbackScreen />);

    await waitFor(() => {
      expect(exchangedTicket).toBe("single_use_mobile_ticket_987654321");
    });
    await waitFor(() => {
      expect(mockRouter.replace).toHaveBeenCalledWith("/");
    });
    expect(mockSecureStore.get(AUTH_SESSION_STORAGE_KEY)).toContain(
      "mob_google_bearer_token_abcdef123456",
    );
  });
});
