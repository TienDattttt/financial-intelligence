// @vitest-environment jsdom
import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import OpsQaPage from "@/app/ops/qa/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/ops/qa",
  useSearchParams: () => new URLSearchParams(""),
}));

const OPS_SESSION = {
  authenticated: true,
  auth_configured: true,
  user: {
    user_id: "00000000-0000-0000-0000-000000000099",
    email: "ops@finintel.vn",
    display_name: "Vận Hành Nội Bộ",
    role: "INTERNAL_OPS",
    consents: [],
    active_sessions_count: 1,
    created_at: "2026-01-01T00:00:00Z",
  },
};

function renderOps() {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={client}>
      <OpsQaPage />
    </QueryClientProvider>,
  );
}

describe("Task 8: Ops QA Workbench Sync, Details, Audit Logs & HITL Summary (C8, C22, C24)", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("triggers POST /api/v3/ops/qa-queue/sync, renders details_json/decision/root_cause_note, and disables RESOLVED ticket mutations (C8)", async () => {
    let syncCalled = 0;

    const resolvedTicket = {
      ticket_id: "t-resolved-1",
      issuer_id: "P01",
      ticker: "P01",
      filing_id: "FIL-P01-2025Q4",
      statement_scope: "CONSOLIDATED",
      period_type: "QUARTER",
      period_end_date: "2025-12-31",
      taxonomy_version: "VAS_TT200_2014",
      rule_code: "BS_IDENTITY_MISMATCH",
      severity: "CRITICAL",
      details_json: JSON.stringify({
        expected_total_assets: "1.500 tỷ VND",
        residual_vnd: 120000000,
      }),
      status: "RESOLVED",
      decision: "KEEP_QUARANTINED",
      assigned_to_user_id: "00000000-0000-0000-0000-000000000099",
      root_cause_note: "Sai lệch bảng cân đối kế toán chưa có bản đính chính từ Sở.",
      latest_revision_no: 2,
      created_at: "2026-12-01T00:00:00Z",
      updated_at: "2026-12-08T00:00:00Z",
      resolved_at: "2026-12-08T10:00:00Z",
      revisions: [],
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.startsWith("/api/v3/auth/session")) {
        return new Response(JSON.stringify(OPS_SESSION), { status: 200 });
      }
      if (url.startsWith("/api/v3/ops/qa-queue") && !url.endsWith("/sync") && method === "GET") {
        return new Response(
          JSON.stringify({
            snapshot_id: "snap-ops-1",
            total: 1,
            items: [resolvedTicket],
          }),
          { status: 200 },
        );
      }
      if (url === "/api/v3/ops/qa-queue/sync" && method === "POST") {
        syncCalled += 1;
        return new Response(
          JSON.stringify({ snapshot_id: "snap-ops-1", synced_count: 3 }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderOps();

    expect(await screen.findByText(/P01 · BS_IDENTITY_MISMATCH/i)).toBeTruthy();

    // Sync button triggers POST /api/v3/ops/qa-queue/sync
    fireEvent.click(screen.getByRole("button", { name: /Đồng bộ từ Snapshot/i }));
    await waitFor(() => {
      expect(syncCalled).toBe(1);
    });
    expect(await screen.findByText(/3 phiếu/i)).toBeTruthy();

    // Ticket details_json, root_cause_note, decision, resolved_at rendered
    expect(screen.getByText(/1\.500 tỷ VND/)).toBeTruthy();
    expect(
      screen.getByText(/Sai lệch bảng cân đối kế toán chưa có bản đính chính từ Sở/i),
    ).toBeTruthy();
    expect(screen.getByText(/Giữ cách ly \(KEEP_QUARANTINED\)/i)).toBeTruthy();
    expect(screen.getByText(/08\/12\/2026/)).toBeTruthy();

    // Mutation buttons disabled when RESOLVED
    expect(
      (screen.getByRole("button", { name: /Nhận xử lý/i }) as HTMLButtonElement).disabled,
    ).toBe(true);
    expect(
      (screen.getByRole("button", { name: /Gửi phiên bản đính chính/i }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
    expect(
      (screen.getByRole("button", { name: /Duyệt nạp lại/i }) as HTMLButtonElement).disabled,
    ).toBe(true);
    expect(
      (screen.getByRole("button", { name: /Giữ cách ly/i }) as HTMLButtonElement).disabled,
    ).toBe(true);
  });

  it("renders Audit Logs and HITL Summary tabs with humanized red-flag labels and zero RF_0x leaks (C8, C24)", async () => {
    const auditUrls: string[] = [];
    const hitlUrls: string[] = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();

      if (url.startsWith("/api/v3/auth/session")) {
        return new Response(JSON.stringify(OPS_SESSION), { status: 200 });
      }
      if (url.startsWith("/api/v3/ops/qa-queue")) {
        return new Response(JSON.stringify({ total: 0, items: [] }), { status: 200 });
      }
      if (url.startsWith("/api/v3/ops/audit-logs")) {
        auditUrls.push(url);
        return new Response(
          JSON.stringify({
            total: 1,
            limit: 30,
            offset: 0,
            items: [
              {
                audit_id: 101,
                actor_user_id: "00000000-0000-0000-0000-000000000099",
                actor_role: "INTERNAL_OPS",
                actor_subject_hash: "h1",
                ip_hash: "ip1",
                action: "QA_TICKET_DECIDED",
                resource_id: "t-resolved-1",
                outcome: "SUCCESS",
                metadata_json: {},
                created_at: "2026-12-09T09:00:00Z",
              },
            ],
          }),
          { status: 200 },
        );
      }
      if (url.startsWith("/api/v3/hitl/summary")) {
        hitlUrls.push(url);
        return new Response(
          JSON.stringify({
            total_feedback: 12,
            overall_false_positive_rate: 0.25,
            mrm_governance_note:
              "Phản hồi chuyên gia dùng để giám sát sai số mô hình, không tự động ghi đè nhãn huấn luyện.",
            items: [
              {
                signal_code: "RF_03_OTHER_RECEIVABLES_ANOMALY",
                icb_code_level2: "2300",
                total_count: 8,
                confirmed_risk_count: 6,
                benign_exception_count: 2,
                false_positive_rate: 0.25,
                top_reason_categories: ["CONSTRUCTION_PROGRESS_BILLING"],
              },
            ],
          }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = renderOps();

    // Switch to Audit Logs tab
    fireEvent.click(await screen.findByRole("tab", { name: /Nhật ký kiểm toán/i }));
    expect(await screen.findByText("QA_TICKET_DECIDED")).toBeTruthy();

    fireEvent.change(screen.getByLabelText(/Lọc hành động kiểm toán/i), {
      target: { value: "AUTH_LOGIN" },
    });
    await waitFor(() => {
      expect(auditUrls.some((u) => u.includes("action=AUTH_LOGIN"))).toBe(true);
    });

    // Switch to HITL Summary tab
    fireEvent.click(screen.getByRole("tab", { name: /Tổng hợp HITL/i }));
    expect(
      await screen.findByText(/giám sát sai số mô hình, không tự động ghi đè/i),
    ).toBeTruthy();
    expect(hitlUrls.length).toBeGreaterThan(0);
    // Signal code humanized via formatRedFlagCodeLabel -> Quy tắc 03, ZERO raw RF_03 token!
    expect(screen.getByText(/Quy tắc 03/i)).toBeTruthy();
    expect(container.textContent).not.toMatch(/\bRF_03\b/);
  });

  it("uses dynamic today default for lifecycle syncDate, paginates lifecycle >50 items, and shows ErrorState retry on query failure (C22)", async () => {
    const todayIso = new Date().toISOString().slice(0, 10);
    const lcOffsets: number[] = [];
    let failQueue = true;

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();

      if (url.startsWith("/api/v3/auth/session")) {
        return new Response(JSON.stringify(OPS_SESSION), { status: 200 });
      }
      if (url.startsWith("/api/v3/ops/qa-queue")) {
        if (failQueue) {
          return new Response(
            JSON.stringify({ detail: "Hàng đợi QA tạm thời không phản hồi." }),
            { status: 503 },
          );
        }
        return new Response(JSON.stringify({ total: 0, items: [] }), { status: 200 });
      }
      if (url.startsWith("/api/v3/ops/issuers/lifecycle")) {
        const parsed = new URL(url, "http://localhost");
        lcOffsets.push(Number(parsed.searchParams.get("offset") ?? "0"));
        return new Response(
          JSON.stringify({
            total: 75,
            limit: 50,
            offset: Number(parsed.searchParams.get("offset") ?? "0"),
            items: [
              {
                issuer_id: "HPG",
                ticker: "HPG",
                exchange: "HOSE",
                fy_end_month: 12,
                recent_events: [],
              },
            ],
          }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderOps();

    // Queue failure shows ErrorState with retry button
    expect(await screen.findByText(/Hàng đợi QA tạm thời không phản hồi/i)).toBeTruthy();
    failQueue = false;
    fireEvent.click(screen.getByRole("button", { name: /Thử lại/i }));
    expect(await screen.findByText(/Không có phiếu cách ly nào khớp bộ lọc/i)).toBeTruthy();

    // Switch to Lifecycle tab
    fireEvent.click(screen.getByRole("tab", { name: /Vòng đời niêm yết/i }));
    const dateInput = (await screen.findByLabelText(/Ngày hiệu lực/i)) as HTMLInputElement;
    expect(dateInput.value).toBe(todayIso);
    expect(dateInput.value).not.toBe("2026-04-01");

    // Paginate lifecycle beyond 50
    const nextBtn = await screen.findByRole("button", { name: /Trang sau/i });
    fireEvent.click(nextBtn);
    await waitFor(() => {
      expect(lcOffsets).toContain(50);
    });
  });
});
