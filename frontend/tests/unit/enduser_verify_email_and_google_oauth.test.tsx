// @vitest-environment jsdom
import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import LoginPage from "@/app/auth/login/page";
import RegisterPage from "@/app/auth/register/page";
import VerifyEmailPage from "@/app/auth/verify-email/page";
import ProfilePage from "@/app/profile/page";

const mockPush = vi.fn();
let currentSearchParams: Record<string, string> = {};

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: mockPush,
    replace: vi.fn(),
  }),
  useSearchParams: () => ({
    get: (key: string) => currentSearchParams[key] ?? null,
  }),
}));

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

function buildMockProfile(emailVerified: boolean) {
  return {
    user_id: "00000000-0000-0000-0000-000000000088",
    email: "investor@finintel.vn",
    display_name: "Lê Nhà Đầu Tư",
    role: "USER",
    email_verified: emailVerified,
    email_verified_at: emailVerified ? "2026-12-09T09:00:00Z" : null,
    consents: [
      {
        purpose: "ACCOUNT_CORE",
        active: true,
        granted: true,
        policy_version: "2026.01",
        recorded_at: "2026-12-01T00:00:00Z",
        withdrawn_at: null,
      },
    ],
    active_sessions_count: 1,
    created_at: "2026-12-01T00:00:00Z",
  };
}

describe("End-user Email Verification & Google OAuth 2.0 PKCE UI", () => {
  beforeEach(() => {
    mockPush.mockReset();
    currentSearchParams = {};
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("shows unverified badge and sends verification email from /profile, or shows verified badge", async () => {
    let requestCount = 0;
    const unverifiedUser = buildMockProfile(false);

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input.toString();
        const method = (init?.method ?? "GET").toUpperCase();

        if (url.startsWith("/api/v3/auth/session") && !url.includes("/sessions")) {
          return new Response(
            JSON.stringify({
              authenticated: true,
              auth_configured: true,
              user: unverifiedUser,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url === "/api/v3/auth/me" && method === "GET") {
          return new Response(JSON.stringify(unverifiedUser), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url === "/api/v3/auth/verify-email/request" && method === "POST") {
          requestCount += 1;
          return new Response(
            JSON.stringify({
              status: "OK",
              message: "Đã gửi hướng dẫn xác thực địa chỉ email.",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.startsWith("/api/v3/auth/sessions")) {
          return new Response(JSON.stringify({ sessions: [] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.startsWith("/api/v3/audit/my-activity")) {
          return new Response(
            JSON.stringify({
              items: [
                {
                  audit_id: 1,
                  actor_user_id: unverifiedUser.user_id,
                  actor_subject_hash: "h1",
                  actor_role: "USER",
                  action: "AUTH_REGISTER",
                  resource_type: "user",
                  resource_id: unverifiedUser.user_id,
                  outcome: "SUCCESS",
                  ip_hash: "ip1",
                  metadata_json: {},
                  created_at: "2026-12-09T08:00:00Z",
                },
                {
                  audit_id: 2,
                  actor_user_id: unverifiedUser.user_id,
                  actor_subject_hash: "h1",
                  actor_role: "USER",
                  action: "WORKSPACE_WATCHLIST_IMPORT",
                  resource_type: "watchlist",
                  resource_id: "wl1",
                  outcome: "SUCCESS",
                  ip_hash: "ip1",
                  metadata_json: {},
                  created_at: "2026-12-09T08:05:00Z",
                },
              ],
              total: 2,
              limit: 30,
              offset: 0,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.startsWith("/api/v3/quota/me")) {
          return new Response(JSON.stringify({ role: "USER", meters: [] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response("{}", { status: 200 });
      }),
    );

    renderWithQuery(<ProfilePage />);

    expect(await screen.findByText(/Chưa xác thực email/i)).toBeTruthy();
    expect(await screen.findByText("Đăng ký tài khoản mới")).toBeTruthy();
    expect(
      await screen.findByText("Đồng bộ danh sách theo dõi từ thiết bị"),
    ).toBeTruthy();
    expect(screen.queryByText("WORKSPACE_WATCHLIST_IMPORT")).toBeNull();
    const sendBtn = screen.getByRole("button", { name: /Gửi email xác thực/i });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      expect(requestCount).toBe(1);
    });
    expect(
      await screen.findByText(/Đã gửi hướng dẫn xác thực địa chỉ email/i),
    ).toBeTruthy();

    cleanup();

    const verifiedUser = buildMockProfile(true);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.startsWith("/api/v3/auth/session") && !url.includes("/sessions")) {
          return new Response(
            JSON.stringify({
              authenticated: true,
              auth_configured: true,
              user: verifiedUser,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url === "/api/v3/auth/me") {
          return new Response(JSON.stringify(verifiedUser), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.startsWith("/api/v3/auth/sessions")) {
          return new Response(JSON.stringify({ sessions: [] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.startsWith("/api/v3/audit/my-activity")) {
          return new Response(
            JSON.stringify({
              items: [
                {
                  audit_id: 1,
                  actor_user_id: unverifiedUser.user_id,
                  actor_subject_hash: "h1",
                  actor_role: "USER",
                  action: "AUTH_REGISTER",
                  resource_type: "user",
                  resource_id: unverifiedUser.user_id,
                  outcome: "SUCCESS",
                  ip_hash: "ip1",
                  metadata_json: {},
                  created_at: "2026-12-09T08:00:00Z",
                },
                {
                  audit_id: 2,
                  actor_user_id: unverifiedUser.user_id,
                  actor_subject_hash: "h1",
                  actor_role: "USER",
                  action: "WORKSPACE_WATCHLIST_IMPORT",
                  resource_type: "watchlist",
                  resource_id: "wl1",
                  outcome: "SUCCESS",
                  ip_hash: "ip1",
                  metadata_json: {},
                  created_at: "2026-12-09T08:05:00Z",
                },
              ],
              total: 2,
              limit: 30,
              offset: 0,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.startsWith("/api/v3/quota/me")) {
          return new Response(JSON.stringify({ role: "USER", meters: [] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response("{}", { status: 200 });
      }),
    );

    renderWithQuery(<ProfilePage />);
    expect(await screen.findByText(/Đã xác thực email/i)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Gửi email xác thực/i })).toBeNull();
  });

  it("auto-confirms ?token=... on /auth/verify-email and supports manual token submission", async () => {
    currentSearchParams = { token: "hmac_verify_token_abc123456789" };
    let confirmedToken = "";

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url === "/api/v3/auth/verify-email/confirm") {
          const parsed = JSON.parse(String(init?.body ?? "{}")) as { token?: string };
          confirmedToken = parsed.token ?? "";
          return new Response(
            JSON.stringify({
              status: "OK",
              email_verified: true,
              email_verified_at: "2026-12-09T10:00:00Z",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        return new Response("{}", { status: 200 });
      }),
    );

    renderWithQuery(<VerifyEmailPage />);

    await waitFor(() => {
      expect(confirmedToken).toBe("hmac_verify_token_abc123456789");
    });
    expect(
      await screen.findByText(/Địa chỉ email của bạn đã được xác thực thành công/i),
    ).toBeTruthy();
  });

  it("renders Google OAuth PKCE continuation link when enabled and displays oauth_error alert", async () => {
    currentSearchParams = {
      next: "/watchlist",
      oauth_error: "cancelled",
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url === "/api/v3/auth/google/status") {
          return new Response(JSON.stringify({ enabled: true }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response("{}", { status: 200 });
      }),
    );

    renderWithQuery(<LoginPage />);

    expect(
      await screen.findByText(/Bạn đã hủy thao tác xác thực với Google/i),
    ).toBeTruthy();

    const googleLink = await screen.findByRole("link", {
      name: /Tiếp tục với Google/i,
    });
    expect(googleLink.getAttribute("href")).toBe(
      "/api/v3/auth/google/start?platform=web&next=%2Fwatchlist",
    );

    cleanup();
    render(<RegisterPage />);
    const regGoogleLink = await screen.findByRole("link", {
      name: /Tiếp tục với Google/i,
    });
    expect(regGoogleLink.getAttribute("href")).toBe(
      "/api/v3/auth/google/start?platform=web&next=%2F",
    );
  });
});
