// @vitest-environment jsdom
import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ProfilePage from "@/app/profile/page";

const mockPush = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: mockPush,
    replace: vi.fn(),
  }),
  useSearchParams: () => ({
    get: () => null,
  }),
}));

const MOCK_USER = {
  user_id: "00000000-0000-0000-0000-000000000042",
  email: "analyst@finintel.vn",
  display_name: "Nguyễn Phân Tích",
  role: "RESEARCHER",
  consents: [
    {
      purpose: "ACCOUNT_CORE",
      active: true,
      policy_version: "2026.01",
      updated_at: "2026-12-01T00:00:00Z",
    },
    {
      purpose: "ALERT_NOTIFICATIONS",
      active: true,
      policy_version: "2026.01",
      updated_at: "2026-12-01T00:00:00Z",
    },
  ],
  active_sessions_count: 2,
  created_at: "2026-01-15T00:00:00Z",
};

function makeProfileFetchMock(overrides?: {
  exportStatus?: number;
  exportDetail?: string;
  logoutStatus?: number;
  logoutDetail?: string;
}) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();

    if (url.startsWith("/api/v3/auth/session") && !url.includes("/sessions")) {
      return new Response(
        JSON.stringify({
          authenticated: true,
          auth_configured: true,
          user: MOCK_USER,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }

    if (url === "/api/v3/auth/me" && method === "GET") {
      return new Response(JSON.stringify(MOCK_USER), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }

    if (url === "/api/v3/auth/me/export" && method === "GET") {
      const status = overrides?.exportStatus ?? 200;
      if (status !== 200) {
        return new Response(
          JSON.stringify({
            detail:
              overrides?.exportDetail ??
              "Bạn chỉ có thể xuất dữ liệu cá nhân tối đa 3 lần mỗi giờ.",
          }),
          { status, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(
        JSON.stringify({ user: MOCK_USER, watchlists: [], notes: [] }),
        {
          status: 200,
          headers: {
            "Content-Type": "application/json",
            "Content-Disposition": 'attachment; filename="finintel-pdpl-42.json"',
          },
        },
      );
    }

    if (url.startsWith("/api/v3/auth/sessions") && method === "GET") {
      return new Response(
        JSON.stringify({
          sessions: [
            {
              session_id: "sess-web-1",
              is_current: true,
              device_label: "Chrome 131 (Windows 11)",
              created_at: "2026-12-01T08:00:00Z",
              last_seen_at: "2026-12-09T06:00:00Z",
              expires_at: "2026-12-15T08:00:00Z",
            },
            {
              session_id: "sess-mob-2",
              is_current: false,
              device_label: "iPhone 16 Pro (iOS 18)",
              created_at: "2026-12-05T10:00:00Z",
              last_seen_at: "2026-12-08T22:30:00Z",
              expires_at: "2026-12-20T10:00:00Z",
            },
          ],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }

    if (url.startsWith("/api/v3/audit/my-activity")) {
      return new Response(
        JSON.stringify({ items: [], total: 0, limit: 30, offset: 0 }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }

    if (url.startsWith("/api/v3/quota/me")) {
      return new Response(
        JSON.stringify({
          role: "RESEARCHER",
          meters: [],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }

    if (url === "/api/v3/auth/logout" && method === "POST") {
      const status = overrides?.logoutStatus ?? 200;
      if (status !== 200) {
        return new Response(
          JSON.stringify({
            detail: overrides?.logoutDetail ?? "Dịch vụ đăng xuất tạm thời gián đoạn.",
          }),
          { status, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({ message: "Đã đăng xuất." }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }

    if (url === "/api/v3/auth/password-change" && method === "POST") {
      return new Response(JSON.stringify({ message: "Đã đổi mật khẩu." }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }

    return new Response(JSON.stringify({ detail: `Unhandled ${method} ${url}` }), {
      status: 404,
      headers: { "Content-Type": "application/json" },
    });
  });
}

function renderProfile() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <ProfilePage />
    </QueryClientProvider>,
  );
}

describe("Task 3: Profile PDPL Export, Copyable Account ID, Session Metadata & Password Policy (C3, C10, C23, C24)", () => {
  beforeEach(() => {
    mockPush.mockReset();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("displays copyable user_id and copies it via navigator.clipboard.writeText (C3)", async () => {
    const fetchMock = makeProfileFetchMock();
    vi.stubGlobal("fetch", fetchMock);
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });

    renderProfile();

    const userIdInput = (await screen.findByLabelText(/Mã tài khoản/i)) as HTMLInputElement;
    expect(userIdInput.value).toBe("00000000-0000-0000-0000-000000000042");
    expect(userIdInput.readOnly).toBe(true);

    const copyBtn = screen.getByRole("button", { name: /Sao chép mã tài khoản/i });
    fireEvent.click(copyBtn);

    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith("00000000-0000-0000-0000-000000000042");
    });
    expect(await screen.findByText(/Đã sao chép mã tài khoản/i)).toBeTruthy();
  });

  it("exports PDPL JSON archive via GET /api/v3/auth/me/export and handles 429 rate-limit cleanly (C3)", async () => {
    const fetchMock = makeProfileFetchMock();
    vi.stubGlobal("fetch", fetchMock);
    const createObjectURL = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:finintel-pdpl");
    const revokeObjectURL = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    const anchorClick = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);

    renderProfile();

    const exportBtn = await screen.findByRole("button", {
      name: /Tải bản sao dữ liệu cá nhân \(\.json\)/i,
    });
    fireEvent.click(exportBtn);

    await waitFor(() => {
      const exportCall = fetchMock.mock.calls.find(
        ([u]) => String(u) === "/api/v3/auth/me/export",
      );
      expect(exportCall).toBeTruthy();
      expect((exportCall?.[1] as RequestInit | undefined)?.credentials).toBe("include");
      expect(createObjectURL).toHaveBeenCalledTimes(1);
      expect(anchorClick).toHaveBeenCalledTimes(1);
      expect(revokeObjectURL).toHaveBeenCalledWith("blob:finintel-pdpl");
    });

    cleanup();
    const rateLimitedFetch = makeProfileFetchMock({
      exportStatus: 429,
      exportDetail: "Bạn chỉ có thể xuất dữ liệu cá nhân tối đa 3 lần mỗi giờ.",
    });
    vi.stubGlobal("fetch", rateLimitedFetch);
    renderProfile();

    const exportBtn2 = await screen.findByRole("button", {
      name: /Tải bản sao dữ liệu cá nhân \(\.json\)/i,
    });
    fireEvent.click(exportBtn2);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/tối đa 3 lần mỗi giờ/i);
  });

  it("renders session device_label and Vietnamese last_seen_at metadata on active sessions (C10-profile)", async () => {
    vi.stubGlobal("fetch", makeProfileFetchMock());
    renderProfile();

    expect(await screen.findByText(/iPhone 16 Pro \(iOS 18\)/i)).toBeTruthy();
    expect(screen.getByText(/Chrome 131 \(Windows 11\)/i)).toBeTruthy();
    expect(screen.getByText(/Hoạt động gần nhất: 09\/12\/2026/i)).toBeTruthy();
    expect(screen.getByText(/Hoạt động gần nhất: 08\/12\/2026/i)).toBeTruthy();
  });

  it("enforces strong password complexity on ProfilePage password change matching RegisterPage (C23)", async () => {
    const fetchMock = makeProfileFetchMock();
    vi.stubGlobal("fetch", fetchMock);
    renderProfile();

    const currInput = await screen.findByLabelText(/Mật khẩu hiện tại/i);
    const newInput = screen.getByLabelText(/Mật khẩu mới/i);

    fireEvent.change(currInput, { target: { value: "CurrentStrong!2026" } });
    fireEvent.change(newInput, { target: { value: "abcdefghijkl" } });
    fireEvent.click(screen.getByRole("button", { name: /Cập nhật mật khẩu/i }));

    const err = await screen.findByRole("alert");
    expect(err.textContent).toMatch(
      /tối thiểu 12 ký tự.*kết hợp chữ cái với chữ số hoặc ký tự đặc biệt/i,
    );
    const pwCalls = fetchMock.mock.calls.filter(
      ([u]) => String(u) === "/api/v3/auth/password-change",
    );
    expect(pwCalls).toHaveLength(0);
  });

  it("catches logout failure via useLogoutMutation and renders role=alert without unhandled rejection (C23, C24)", async () => {
    const fetchMock = makeProfileFetchMock({
      logoutStatus: 503,
      logoutDetail: "Dịch vụ đăng xuất tạm thời gián đoạn.",
    });
    vi.stubGlobal("fetch", fetchMock);
    renderProfile();

    const logoutBtn = await screen.findByRole("button", { name: /^Đăng xuất$/i });
    fireEvent.click(logoutBtn);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/Dịch vụ đăng xuất tạm thời gián đoạn/i);
    expect(mockPush).not.toHaveBeenCalled();
  });
});
