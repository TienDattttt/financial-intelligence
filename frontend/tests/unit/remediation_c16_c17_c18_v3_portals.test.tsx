// @vitest-environment jsdom
import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import AlertsCenterPage from "@/app/alerts/page";
import DevelopersPortalPage from "@/app/developers/page";
import PrivateScoringPage from "@/app/private-scoring/page";
import { privateCreditApi } from "@/lib/auth-api";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/alerts",
  useSearchParams: () => new URLSearchParams(""),
}));

function renderWithClient(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const RESEARCHER_SESSION = {
  authenticated: true,
  auth_configured: true,
  user: {
    user_id: "00000000-0000-0000-0000-000000000042",
    email: "researcher@finintel.vn",
    display_name: "Nhà Nghiên Cứu",
    role: "RESEARCHER",
    consents: [],
    active_sessions_count: 1,
    created_at: "2026-01-01T00:00:00Z",
  },
};

describe("Task 7: Alerts System-Ticker/Push/Pagination, Private Scoring Controls & Developers Diagnostics (C16, C17, C18, C24)", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("suppresses AI investigation & /companies/FININTEL links on system notices, supports push/is_active/devices, and paginates inbox (C16)", async () => {
    const notificationOffsets: number[] = [];
    let lastSubPutBody: Record<string, unknown> | null = null;
    const deletedDevices: string[] = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.startsWith("/api/v3/auth/session")) {
        return new Response(JSON.stringify(RESEARCHER_SESSION), { status: 200 });
      }
      if (url.startsWith("/api/v3/workspace/watchlists")) {
        return new Response(
          JSON.stringify({
            watchlists: [],
            limits: { max_watchlists: 5, max_items_per_watchlist: 50 },
          }),
          { status: 200 },
        );
      }
      if (url.startsWith("/api/v3/alerts/notifications")) {
        const parsed = new URL(url, "http://localhost");
        const offset = Number(parsed.searchParams.get("offset") ?? "0");
        notificationOffsets.push(offset);
        return new Response(
          JSON.stringify({
            items: [
              {
                notification_id: "n-sys",
                ticker: "FININTEL",
                event_type: "SYSTEM_NOTICE",
                severity: "INFO",
                title_vi: "Thiết bị nhận thông báo đẩy đã đạt giới hạn 5 thiết bị",
                company_url: "/alerts",
                evidence: {},
                is_read: false,
                read_at: null,
                created_at: "2026-12-09T08:00:00Z",
              },
              {
                notification_id: "n-hpg",
                ticker: "HPG",
                event_type: "RISK_TIER_UPGRADE",
                severity: "HIGH",
                title_vi: "HPG: Nhóm cảnh báo rủi ro chuyển sang R3",
                company_url: "/companies/HPG",
                evidence: {},
                is_read: false,
                read_at: null,
                created_at: "2026-12-09T07:00:00Z",
              },
            ],
            total: 75,
            unread_count: 2,
            limit: 50,
            offset,
          }),
          { status: 200 },
        );
      }
      if (url === "/api/v3/alerts/subscriptions") {
        if (method === "PUT") {
          lastSubPutBody = JSON.parse(String(init?.body ?? "{}"));
        }
        return new Response(
          JSON.stringify({
            subscription_id: "sub-1",
            watchlist_id: null,
            event_types: ["RISK_TIER_UPGRADE"],
            in_app_enabled: true,
            push_enabled: true,
            email_digest_enabled: false,
            email_frequency: "DAILY_DIGEST",
            telegram_enabled: false,
            telegram_chat_id: null,
            webhook_enabled: false,
            webhook_url: null,
            webhook_secret_configured: false,
            merton_dtd_threshold: 1.5,
            is_active: true,
            has_alert_consent: true,
            updated_at: "2026-12-09T00:00:00Z",
          }),
          { status: 200 },
        );
      }
      if (url === "/api/v3/alerts/devices" && method === "GET") {
        return new Response(
          JSON.stringify({
            devices: [
              {
                device_id: "dev-iphone-1",
                platform: "ios",
                device_label: "iPhone 16 Pro",
                expo_push_token: "ExponentPushToken[abc123]",
                is_active: true,
                created_at: "2026-12-01T00:00:00Z",
                updated_at: "2026-12-09T05:00:00Z",
              },
            ],
          }),
          { status: 200 },
        );
      }
      if (url.startsWith("/api/v3/alerts/devices/") && method === "DELETE") {
        const id = decodeURIComponent(url.split("/").pop() ?? "");
        deletedDevices.push(id);
        return new Response(JSON.stringify({ device_id: id, status: "OK" }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = renderWithClient(<AlertsCenterPage />);

    expect(await screen.findByText(/đạt giới hạn 5 thiết bị/i)).toBeTruthy();

    // System ticker FININTEL must NOT have a /companies/FININTEL link, and only 1 "Điều tra AI" button (for HPG)
    expect(container.querySelector('a[href="/companies/FININTEL"]')).toBeNull();
    expect(container.querySelector('a[href="/companies/HPG"]')).not.toBeNull();
    expect(screen.getAllByRole("button", { name: /Điều tra AI/i })).toHaveLength(1);

    // Inbox pagination beyond first page
    fireEvent.click(screen.getByRole("button", { name: /Trang sau/i }));
    await waitFor(() => {
      expect(notificationOffsets).toContain(50);
    });

    // Switch to Channels tab: devices list + push_enabled + is_active toggles
    fireEvent.click(screen.getByRole("tab", { name: /Cấu hình kênh nhận/i }));
    expect(await screen.findByText(/iPhone 16 Pro/i)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Gỡ thiết bị iPhone 16 Pro/i }));
    await waitFor(() => {
      expect(deletedDevices).toEqual(["dev-iphone-1"]);
    });

    fireEvent.click(screen.getByLabelText(/Kích hoạt nhận cảnh báo/i));
    fireEvent.click(screen.getByLabelText(/Bật thông báo đẩy di động/i));
    fireEvent.click(screen.getByRole("button", { name: /Lưu cấu hình cảnh báo/i }));

    await waitFor(() => {
      expect(lastSubPutBody).toMatchObject({
        is_active: false,
        push_enabled: false,
      });
    });
  });

  it("exposes Private Scoring metadata upload fields, QG1 warnings, parsed lines, DuPont breakdown, >5 dossiers, and retained scores (C17, C24)", async () => {
    const getUrlSpy = vi.spyOn(privateCreditApi, "getTemplateUrl");
    let capturedFormData: FormData | null = null;

    const sixDossiers = Array.from({ length: 6 }, (_, idx) => ({
      dossier_id: `dos-${idx + 1}`,
      company_name: `Doanh nghiệp Tư nhân ${idx + 1}`,
      tax_code: `030000000${idx + 1}`,
      taxonomy_version: "VAS_TT99_2025",
      statement_scope: "SEPARATE",
      qg1_status: "WARNING",
      periods: ["2025-12-31"],
      created_at: "2026-12-09T00:00:00Z",
      retention_expires_at: "2027-01-08T00:00:00Z",
    }));

    const makePreview = (id: string, name: string) => ({
      dossier_id: id,
      company_name: name,
      tax_code: "0301234567",
      icb_code_level2: "1700",
      statement_scope: "SEPARATE",
      period_type: "QUARTER",
      audit_status: "AUDITED",
      audit_opinion: "QUALIFIED",
      taxonomy_version: "VAS_TT99_2025",
      periods: ["2025-12-31"],
      processing_mode: "LOCAL_SERVER_ONLY",
      retention_days: 30,
      retention_expires_at: "2027-01-08T00:00:00Z",
      created_at: "2026-12-09T00:00:00Z",
      source_filename: "bctc.xlsx",
      source_sha256: "abcdef0123456789abcdef0123456789",
      qg1: {
        status: "WARNING",
        can_score: true,
        discrepancies: [],
        warnings: ["Chênh lệch làm tròn 1 triệu đồng tại khoản mục phải thu ngắn hạn."],
        info_signals: [],
      },
      lines: [
        {
          statement_type: "BALANCE_SHEET",
          vas_code: "270",
          metric_id: "total_assets",
          line_label_vn: "Tổng cộng tài sản",
          values_by_period: { "2025-12-31": 125_000_000_000 },
        },
      ],
    });

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.startsWith("/api/v3/auth/session")) {
        return new Response(JSON.stringify(RESEARCHER_SESSION), { status: 200 });
      }
      if (url.startsWith("/api/v3/private-credit/template.xlsx")) {
        return new Response(new Blob(["PK\x03\x04"]), { status: 200 });
      }
      if (url === "/api/v3/private-credit/dossiers" && method === "GET") {
        return new Response(JSON.stringify({ items: sixDossiers }), { status: 200 });
      }
      if (url === "/api/v3/private-credit/parse" && method === "POST") {
        capturedFormData = init?.body as FormData;
        return new Response(JSON.stringify(makePreview("dos-1", "Doanh nghiệp Tư nhân 1")), {
          status: 201,
        });
      }
      if (url.startsWith("/api/v3/private-credit/dossiers/dos-") && method === "GET") {
        const id = decodeURIComponent(url.split("/").pop() ?? "dos-1");
        const num = id.split("-")[1] ?? "1";
        return new Response(JSON.stringify(makePreview(id, `Doanh nghiệp Tư nhân ${num}`)), {
          status: 200,
        });
      }
      if (url.endsWith("/score") && method === "POST") {
        return new Response(
          JSON.stringify({
            dossier_id: "dos-1",
            company_name: "Doanh nghiệp Tư nhân 1",
            tax_code: "0301234567",
            scored_period_end_date: "2025-12-31",
            qg1_status: "WARNING",
            elapsed_ms: 48,
            ducklake_contaminated: false,
            ml_labels_modified: false,
            ml_assessment: {
              ml_mode: "ACCOUNTING_ONLY_MODE",
              model_version: "v3",
              is_calibrated: true,
              calibrated_distress_prob: 0.082,
              risk_tier: "R2",
              accounting_feature_coverage: 0.92,
              coverage_warning_vi: "Chỉ dùng chỉ số kế toán.",
              missing_market_tt96_features: ["merton_dtd"],
            },
            classical: {
              altman_z_double_prime: 2.95,
              altman_zone: "SAFE_ZONE",
              piotroski_f_score: 7,
              piotroski_valid_components_count: 9,
              beneish_m8_score: -2.4,
              beneish_flag: "VALID",
            },
            ratios: {
              roa: 0.09,
              roe_total: 0.165,
              debt_to_equity: 0.85,
              interest_coverage: 4.5,
            },
            ratio_flags: {},
            dupont: {
              dupont_valid_flag: true,
              roe_total: 0.165,
              roe_parent: 0.162,
              tax_burden: 0.8,
              interest_burden: 0.88,
              ebit_margin: 0.145,
              asset_turnover: 0.87,
              equity_multiplier_total: 1.85,
            },
            stress_test: {
              stressed_ebit_vnd: 15_000_000_000,
              stressed_interest_coverage: 3.1,
            },
            red_flags: [],
          }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:tpl");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);

    renderWithClient(<PrivateScoringPage />);

    // All 6 dossiers rendered (no .slice(0, 5) truncation)
    expect(await screen.findByText("Doanh nghiệp Tư nhân 6")).toBeTruthy();

    // Template download invokes getTemplateUrl
    fireEvent.click(screen.getByRole("button", { name: /Tải mẫu Excel TT99\/2025/i }));
    await waitFor(() => {
      expect(getUrlSpy).toHaveBeenCalledWith("VAS_TT99_2025");
    });

    // Upload form sends period_type, audit_status, audit_opinion, fiscal_year_start_month
    fireEvent.change(screen.getByLabelText(/Tên doanh nghiệp/i), {
      target: { value: "Doanh nghiệp Tư nhân 1" },
    });
    fireEvent.change(screen.getByLabelText(/Kỳ báo cáo/i), {
      target: { value: "QUARTER" },
    });
    fireEvent.change(screen.getByLabelText(/Trạng thái kiểm toán/i), {
      target: { value: "AUDITED" },
    });
    fireEvent.change(screen.getByLabelText(/Ý kiến kiểm toán/i), {
      target: { value: "QUALIFIED" },
    });
    fireEvent.change(screen.getByLabelText(/Tháng bắt đầu năm tài chính/i), {
      target: { value: "4" },
    });

    const fileInput = screen.getByLabelText(/Tệp Excel BCTC/i);
    const xlsxFile = new File(["PK\x03\x04"], "bctc.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    fireEvent.change(fileInput, { target: { files: [xlsxFile] } });
    fireEvent.click(screen.getByRole("button", { name: /Tải lên & Kiểm tra QG1/i }));

    await waitFor(() => {
      expect(capturedFormData).not.toBeNull();
    });
    expect(capturedFormData!.get("period_type")).toBe("QUARTER");
    expect(capturedFormData!.get("audit_status")).toBe("AUDITED");
    expect(capturedFormData!.get("audit_opinion")).toBe("QUALIFIED");
    expect(capturedFormData!.get("fiscal_year_start_month")).toBe("4");

    // QG1 warnings + parsed lines table rendered
    expect(
      await screen.findByText(/Chênh lệch làm tròn 1 triệu đồng tại khoản mục phải thu ngắn hạn/i),
    ).toBeTruthy();
    expect(screen.getByText(/Tổng cộng tài sản/i)).toBeTruthy();

    // Score dossier 1 -> DuPont 5-factor breakdown rendered
    fireEvent.click(screen.getByRole("button", { name: /Chấm điểm định lượng/i }));
    expect(await screen.findByText(/Phân rã DuPont/i)).toBeTruthy();

    // Switch to dossier 2, then back to dossier 1 -> scoreResult for dossier 1 is retained!
    fireEvent.click(screen.getByText("Doanh nghiệp Tư nhân 2"));
    await waitFor(() => {
      expect(screen.queryByText(/Phân rã DuPont/i)).toBeNull();
    });
    fireEvent.click(screen.getByText("Doanh nghiệp Tư nhân 1"));
    expect(await screen.findByText(/Phân rã DuPont/i)).toBeTruthy();
  });

  it("supports raw-statement scope & expires_in_days key creation, webhook diagnostics, and usage date/endpoint filters on /developers (C18)", async () => {
    let createdKeyPayload: Record<string, unknown> | null = null;
    const usageQueries: string[] = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.startsWith("/api/v3/auth/session")) {
        return new Response(JSON.stringify(RESEARCHER_SESSION), { status: 200 });
      }
      if (url === "/api/v3/b2b/keys" && method === "GET") {
        return new Response(
          JSON.stringify({
            items: [],
            raw_redistribution_enabled: true,
            default_rate_limit_per_min: 30,
            default_daily_limit: 1000,
          }),
          { status: 200 },
        );
      }
      if (url === "/api/v3/b2b/keys" && method === "POST") {
        createdKeyPayload = JSON.parse(String(init?.body ?? "{}"));
        return new Response(
          JSON.stringify({
            key: {
              key_id: "k-raw-1",
              name: "Raw Corpus Key",
              key_prefix: "fi_res_99887766",
              scopes: (createdKeyPayload?.scopes as string[]) ?? [],
              rate_limit_per_min: 30,
              daily_limit: 1000,
              is_active: true,
              expires_at: "2027-03-09T00:00:00Z",
              created_at: "2026-12-09T00:00:00Z",
            },
            plaintext_key: "fi_res_99887766_secret_once",
          }),
          { status: 200 },
        );
      }
      if (url.startsWith("/api/v3/b2b/usage")) {
        usageQueries.push(url);
        return new Response(
          JSON.stringify({
            from_date: "2026-12-01",
            to_date: "2026-12-09",
            total_requests: 30,
            total_cache_hits: 10,
            daily: [
              {
                usage_date: "2026-12-08",
                key_id: "k1",
                key_prefix: "fi_res_1111",
                endpoint: "/api/v3/open/screener",
                status_class: "2xx",
                request_count: 20,
                cache_hits: 8,
              },
              {
                usage_date: "2026-12-09",
                key_id: "k1",
                key_prefix: "fi_res_1111",
                endpoint: "/api/v3/open/companies/{ticker}/risk",
                status_class: "2xx",
                request_count: 10,
                cache_hits: 2,
              },
            ],
          }),
          { status: 200 },
        );
      }
      if (url === "/api/v3/b2b/webhooks" && method === "GET") {
        return new Response(
          JSON.stringify({
            items: [
              {
                endpoint_id: "wh-broken-1",
                label: "Broken Hook",
                url: "https://hooks.example.com/broken",
                event_types: ["RISK_TIER_UPGRADE", "MERTON_DTD_BREACH"],
                secret_configured: true,
                is_active: false,
                last_status: 502,
                last_error: "HTTP 502 Bad Gateway sau 10 lần liên tiếp",
                last_delivered_at: "2026-12-08T15:00:00Z",
                created_at: "2026-12-01T00:00:00Z",
              },
            ],
          }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithClient(<DevelopersPortalPage />);

    // Webhook circuit-breaker & diagnostics displayed
    expect(await screen.findByText(/Tạm ngắt cầu chì/i)).toBeTruthy();
    expect(screen.getByText(/HTTP 502 Bad Gateway/i)).toBeTruthy();
    expect(screen.getAllByText(/Merton DTD/i).length).toBeGreaterThanOrEqual(2);

    // Select read:raw_statements scope + expires_in_days = 90
    const rawCheckbox = screen.getByLabelText(/read:raw_statements/i) as HTMLInputElement;
    expect(rawCheckbox.disabled).toBe(false);
    fireEvent.click(rawCheckbox);

    fireEvent.change(screen.getByLabelText(/Thời hạn khóa \(ngày\)/i), {
      target: { value: "90" },
    });
    fireEvent.change(screen.getByLabelText("Tên API Key"), {
      target: { value: "Raw Corpus Key" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Tạo API Key" }));

    await waitFor(() => {
      expect(createdKeyPayload).not.toBeNull();
    });
    expect(createdKeyPayload!.expires_in_days).toBe(90);
    expect(createdKeyPayload!.scopes).toContain("read:raw_statements");

    // Usage date & endpoint filter
    fireEvent.change(screen.getByLabelText(/Từ ngày sử dụng/i), {
      target: { value: "2026-12-01" },
    });
    fireEvent.change(screen.getByLabelText(/Đến ngày sử dụng/i), {
      target: { value: "2026-12-09" },
    });
    await waitFor(() => {
      expect(
        usageQueries.some((u) => u.includes("from=2026-12-01") && u.includes("to=2026-12-09")),
      ).toBe(true);
    });

    fireEvent.change(screen.getByLabelText(/Lọc theo Endpoint/i), {
      target: { value: "/api/v3/open/screener" },
    });
    expect(screen.getByText(/20 req/i)).toBeTruthy();
    expect(screen.queryByText(/10 req/i)).toBeNull();
  });
});
