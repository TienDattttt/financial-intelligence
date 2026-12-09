// @vitest-environment jsdom
import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppShell } from "@/components/layout/AppShell";
import { CommandSearch } from "@/components/layout/CommandSearch";
import {
  AUTH_SESSION_QUERY_KEY,
  useClearAuthSessionAndWorkspace,
  useInvalidateAuthAndWorkspace,
  WORKSPACE_WATCHLISTS_QUERY_KEY,
} from "@/hooks/use-auth-workspace";
import { clearLocalWatchlist } from "@/lib/watchlist-store";

const mockPush = vi.fn();
let mockCommandOpen = false;
const mockSetCommandOpen = vi.fn((next: boolean) => {
  mockCommandOpen = next;
});

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: mockPush, replace: vi.fn() }),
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
    commandOpen: mockCommandOpen,
    setCommandOpen: mockSetCommandOpen,
    themePreference: "light",
    resolvedTheme: "light",
    setThemePreference: vi.fn(),
  }),
}));

vi.mock("@/components/providers/overlay-context", () => ({
  useForensicDrawerActions: () => ({ closeForensicDrawer: vi.fn() }),
  useOverlayState: () => ({
    commandOpen: mockCommandOpen,
    forensicDrawer: { open: false, ticker: "" },
    closeForensicDrawer: vi.fn(),
  }),
}));

vi.mock("@/hooks/use-finintel-queries", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/use-finintel-queries")>();
  return {
    ...actual,
    useAllIssuers: () => ({
      isLoading: false,
      data: [
        {
          issuer_id: "HPG",
          ticker: "HPG",
          company_name_vn: "Tập đoàn Hòa Phát",
          exchange: "HOSE",
          icb_name_level2: "Tài nguyên cơ bản",
          icb_name_level3: "Thép",
        },
        {
          issuer_id: "FPT",
          ticker: "FPT",
          company_name_vn: "Công ty Cổ phần FPT",
          exchange: "HOSE",
          icb_name_level2: "Công nghệ thông tin",
          icb_name_level3: "Phần mềm",
        },
      ],
    }),
    useRatioLineage: () => ({ data: null, isLoading: false, isError: false }),
    useMetaDictionary: () => ({ data: null, isLoading: false }),
  };
});

vi.mock("@/hooks/use-prefetch", () => ({
  useFinintelPrefetch: () => ({ prefetchNavRoute: vi.fn() }),
}));

describe("Group C Remediation: C2, C5, C12", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockSetCommandOpen.mockClear();
    mockCommandOpen = false;
    clearLocalWatchlist();
  });

  afterEach(() => {
    cleanup();
  });

  it("C2: exposes /private-scoring and /developers links in AppShell while keeping /ops/qa gated to INTERNAL_OPS", () => {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, enabled: false } },
    });
    qc.setQueryData(AUTH_SESSION_QUERY_KEY, {
      authenticated: true,
      auth_configured: true,
      user: {
        user_id: "00000000-0000-0000-0000-000000000010",
        email: "researcher@finintel.vn",
        display_name: "Researcher",
        role: "RESEARCHER",
        consents: [],
        active_sessions_count: 1,
        created_at: "2026-01-01T00:00:00Z",
      },
    });

    const { container } = render(
      <QueryClientProvider client={qc}>
        <AppShell>
          <div>Nội dung</div>
        </AppShell>
      </QueryClientProvider>,
    );

    expect(container.querySelector('a[href="/private-scoring"]')).not.toBeNull();
    expect(container.querySelector('a[href="/developers"]')).not.toBeNull();
    expect(container.querySelector('a[href="/ops/qa"]')).toBeNull();
  });

  it("C12: CommandSearch reads deduplicated server watchlists when authenticated and exposes all 5 missing pages", async () => {
    mockCommandOpen = true;
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, enabled: false } },
    });
    qc.setQueryData(AUTH_SESSION_QUERY_KEY, {
      authenticated: true,
      auth_configured: true,
      user: {
        user_id: "00000000-0000-0000-0000-000000000011",
        email: "ops@finintel.vn",
        display_name: "Ops User",
        role: "INTERNAL_OPS",
        consents: [],
        active_sessions_count: 1,
        created_at: "2026-01-01T00:00:00Z",
      },
    });
    qc.setQueryData(WORKSPACE_WATCHLISTS_QUERY_KEY, {
      watchlists: [
        {
          watchlist_id: "wl-1",
          name: "Chính",
          is_default: true,
          items: ["HPG", "FPT"],
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
        {
          watchlist_id: "wl-2",
          name: "Phụ",
          is_default: false,
          items: ["FPT"],
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
      ],
      limits: {
        max_watchlists: 5,
        max_items_per_watchlist: 50,
        max_notes: 100,
        max_saved_screens: 10,
      },
    });

    render(
      <QueryClientProvider client={qc}>
        <CommandSearch />
      </QueryClientProvider>,
    );

    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("2 mã đang theo dõi");
    expect(dialog.textContent).toContain("/alerts");
    expect(dialog.textContent).toContain("/profile");
    expect(dialog.textContent).toContain("/private-scoring");
    expect(dialog.textContent).toContain("/developers");
    expect(dialog.textContent).toContain("/ops/qa");

    fireEvent.click(screen.getByText(/Cổng Open Research API/i));
    expect(mockPush).toHaveBeenCalledWith("/developers");
  });

  it("C5: removes b2b, ops, hitl, and private-credit caches on logout and invalidates alerts & workspace notes on login", async () => {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 60_000 } },
    });

    const sensitiveKeys = [
      ["b2b", "keys"],
      ["b2b", "webhooks"],
      ["ops-qa-queue", "ALL"],
      ["ops-issuer-lifecycle", "", ""],
      ["ops-audit-logs", 50, 0, ""],
      ["hitl-summary", "", ""],
      ["private-credit-dossiers"],
      ["alerts", "notifications"],
      ["workspace", "notes", "HPG"],
    ] as const;

    for (const key of sensitiveKeys) {
      qc.setQueryData(key, { secret: true });
    }

    let clearFn: (() => Promise<void>) | null = null;
    let invalidateFn: (() => Promise<void>) | null = null;

    function Harness() {
      clearFn = useClearAuthSessionAndWorkspace();
      invalidateFn = useInvalidateAuthAndWorkspace();
      return null;
    }

    render(
      <QueryClientProvider client={qc}>
        <Harness />
      </QueryClientProvider>,
    );

    await act(async () => {
      await clearFn!();
    });

    for (const key of sensitiveKeys) {
      expect(qc.getQueryData(key)).toBeUndefined();
    }

    // Re-seed alerts & notes, then verify login invalidation marks them invalidated
    qc.setQueryData(["alerts", "notifications"], { items: [] });
    qc.setQueryData(["workspace", "notes", "HPG"], { notes: [] });
    expect(qc.getQueryState(["alerts", "notifications"])?.isInvalidated).toBe(false);
    expect(qc.getQueryState(["workspace", "notes", "HPG"])?.isInvalidated).toBe(false);

    await act(async () => {
      await invalidateFn!();
    });

    expect(qc.getQueryState(["alerts", "notifications"])?.isInvalidated).toBe(true);
    expect(qc.getQueryState(["workspace", "notes", "HPG"])?.isInvalidated).toBe(true);
  });
});
