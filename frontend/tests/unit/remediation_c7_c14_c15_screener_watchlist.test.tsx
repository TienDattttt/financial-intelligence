// @vitest-environment jsdom
import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WatchlistPage from "@/app/watchlist/page";
import { ScreenerFilterDrawer } from "@/components/screener/ScreenerFilterDrawer";
import { ScreenerSavedBar } from "@/components/screener/ScreenerSavedBar";
import { useSavedScreensWorkspace } from "@/hooks/use-auth-workspace";
import {
  clearLocalSavedScreens,
  countAdvancedScreenerFilters,
  DEFAULT_SCREENER_FILTERS,
  getSavedScreensSnapshot,
  hasActiveV3FinancialFilters,
  saveScreenerView,
} from "@/lib/saved-screens-store";
import {
  addWatchlistTicker,
  clearLocalWatchlist,
} from "@/lib/watchlist-store";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/components/providers/app-providers", () => ({
  useAppState: () => ({
    statementScope: "CONSOLIDATED",
    periodType: "QUARTER",
    periodEndDate: "2025-12-31",
    queryPeriodEndDate: "2025-12-31",
    snapshotId: "snap-c7",
    cacheSnapshotKey: "snap-c7",
  }),
}));

vi.mock("@/hooks/use-finintel-queries", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/use-finintel-queries")>();
  return {
    ...actual,
    useAllIssuers: () => ({
      data: [
        {
          issuer_id: "iss-hpg",
          ticker: "HPG",
          exchange: "HOSE",
          company_name_vn: "Tập đoàn Hòa Phát",
          accounting_regime: "CORPORATE",
          icb_code_level2: "1700",
          icb_name_level2: "Tài nguyên Cơ bản",
          icb_code_level3: "1750",
          icb_name_level3: "Kim loại",
          industry_snapshot_date: "2026-12-01",
          delisted_date: null,
        },
        {
          issuer_id: "iss-fpt",
          ticker: "FPT",
          exchange: "HOSE",
          company_name_vn: "Công ty Cổ phần FPT",
          accounting_regime: "CORPORATE",
          icb_code_level2: "9500",
          icb_name_level2: "Công nghệ",
          icb_code_level3: "9530",
          icb_name_level3: "Phần mềm",
          industry_snapshot_date: "2026-12-01",
          delisted_date: null,
        },
        {
          issuer_id: "iss-vnm",
          ticker: "VNM",
          exchange: "HOSE",
          company_name_vn: "Vinamilk",
          accounting_regime: "CORPORATE",
          icb_code_level2: "3500",
          icb_name_level2: "Thực phẩm",
          icb_code_level3: "3570",
          icb_name_level3: "Sữa",
          industry_snapshot_date: "2026-12-01",
          delisted_date: null,
        },
      ],
      isLoading: false,
    }),
    useMarketChanges: () => ({
      data: { items: [] },
      isLoading: false,
      isError: false,
    }),
  };
});

describe("Task 6: Screener <1024px V3 Filters, Saved Screens Cap/Sync & Watchlist Rename (C7, C14, C15, C24)", () => {
  beforeEach(() => {
    clearLocalWatchlist();
    if (typeof clearLocalSavedScreens === "function") {
      clearLocalSavedScreens();
    }
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("unlocks 13 V3 financial filters below 1024px and counts all 19 advanced filters accurately (C7)", () => {
    expect(hasActiveV3FinancialFilters(DEFAULT_SCREENER_FILTERS)).toBe(false);
    expect(countAdvancedScreenerFilters(DEFAULT_SCREENER_FILTERS)).toBe(0);

    const activeFilters = {
      ...DEFAULT_SCREENER_FILTERS,
      beneish_flag: "HIGH_MANIPULATION_RISK_SCREEN" as const,
      min_f_score: "7",
      cluster_id: "3",
      anomaly_flag: "true" as const,
      min_roe_parent: "15",
      max_pe_ttm: "12",
      min_market_cap_bn_vnd: "5000",
    };
    expect(hasActiveV3FinancialFilters(activeFilters)).toBe(true);
    expect(countAdvancedScreenerFilters(activeFilters)).toBe(7);

    const ref = { current: null };
    const { container } = render(
      <ScreenerFilterDrawer
        mobileFiltersOpen
        setMobileFiltersOpen={vi.fn()}
        qDraft=""
        setQDraft={vi.fn()}
        onSubmitKeyword={vi.fn()}
        updateParams={vi.fn()}
        exchangeOptions={[]}
        exchangeParam=""
        sectorOptions={[]}
        sectorParam=""
        riskTierMenuRef={ref}
        riskTierMenuOpen={false}
        setRiskTierMenuOpen={vi.fn()}
        riskTierTriggerLabel="Tất cả"
        riskTiersParam={[]}
        riskTierOptions={[]}
        applyRiskTiers={vi.fn()}
        altmanOptions={[]}
        altmanParam=""
        advancedFiltersOpen={false}
        setAdvancedFiltersOpen={vi.fn()}
        beneishOptions={[]}
        beneishParam="HIGH_MANIPULATION_RISK_SCREEN"
        fScoreOptions={[]}
        minFParam="7"
        minProbParam=""
        maxProbParam=""
        minRfParam=""
        maxRfParam=""
        toPctDisplay={(v) => v}
        applyFilterPreset={vi.fn()}
        parsedFilters={activeFilters}
        total={42}
      />,
    );

    const advBtn = screen.getByRole("button", { name: /Bộ lọc nâng cao/i });
    expect(advBtn.parentElement?.className).not.toContain("hidden");
    expect(advBtn.textContent).toContain("7");
    // Because V3 filters are active, ScreenerFinancialFilters auto-mounts even when advancedFiltersOpen === false
    expect(container.textContent).toMatch(/ROE|P\/E|Cụm/i);
  });

  it("preserves single-POST saveScreen overwrite, handles renameScreen 403 cap with rollback, and syncs guest screens (C14)", async () => {
    saveScreenerView("Guest ROE Cao", { min_roe_parent: "18" });
    expect(getSavedScreensSnapshot()).toHaveLength(1);

    const calls: Array<{ method: string; url: string; body?: unknown }> = [];
    let failSecondRenamePost = false;
    let atCapForNewName = false;

    const serverScreensState = [
      {
        screen_id: "scr-1",
        name: "Bộ lọc A",
        filters_json: { ...DEFAULT_SCREENER_FILTERS, min_f_score: "6" },
        created_at: "2026-12-01T00:00:00Z",
        updated_at: "2026-12-01T00:00:00Z",
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ method, url, body });

      if (url.startsWith("/api/v3/auth/session")) {
        return new Response(
          JSON.stringify({
            authenticated: true,
            auth_configured: true,
            user: {
              user_id: "00000000-0000-0000-0000-000000000042",
              email: "user@finintel.vn",
              display_name: "User",
              role: "USER",
              consents: [],
              active_sessions_count: 1,
              created_at: "2026-01-01T00:00:00Z",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url === "/api/v3/workspace/saved-screens" && method === "GET") {
        return new Response(JSON.stringify({ screens: serverScreensState }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url === "/api/v3/workspace/saved-screens" && method === "POST") {
        const name = String((body as { name?: string })?.name ?? "");
        const existingIdx = serverScreensState.findIndex(
          (s) => s.name.toLowerCase() === name.toLowerCase(),
        );
        if (existingIdx >= 0) {
          serverScreensState[existingIdx] = {
            ...serverScreensState[existingIdx],
            filters_json: (body as { filters_json: typeof DEFAULT_SCREENER_FILTERS }).filters_json,
            updated_at: "2026-12-09T00:00:00Z",
          };
          return new Response(JSON.stringify(serverScreensState[existingIdx]), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (atCapForNewName && serverScreensState.length >= 1) {
          return new Response(
            JSON.stringify({ detail: "Đã đạt giới hạn bộ lọc đã lưu." }),
            { status: 403, headers: { "Content-Type": "application/json" } },
          );
        }
        if (failSecondRenamePost && name === "Tên Bị Lỗi") {
          return new Response(
            JSON.stringify({ detail: "Tên bộ lọc không hợp lệ." }),
            { status: 422, headers: { "Content-Type": "application/json" } },
          );
        }
        const created = {
          screen_id: `scr-${serverScreensState.length + 2}`,
          name,
          filters_json: (body as { filters_json: typeof DEFAULT_SCREENER_FILTERS }).filters_json,
          created_at: "2026-12-09T00:00:00Z",
          updated_at: "2026-12-09T00:00:00Z",
        };
        serverScreensState.push(created);
        return new Response(JSON.stringify(created), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.startsWith("/api/v3/workspace/saved-screens/") && method === "DELETE") {
        const id = decodeURIComponent(url.split("/").pop() ?? "");
        const idx = serverScreensState.findIndex((s) => s.screen_id === id);
        if (idx >= 0) serverScreensState.splice(idx, 1);
        return new Response(JSON.stringify({ status: "deleted", id }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );

    const { result } = renderHook(() => useSavedScreensWorkspace(), { wrapper });
    await waitFor(() => expect(result.current.isReady).toBe(true));

    // 1. Overwrite existing name -> single POST, zero DELETE
    calls.length = 0;
    await act(async () => {
      const res = await result.current.saveScreen("Bộ lọc A", { min_f_score: "8" });
      expect(res.ok).toBe(true);
    });
    expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(0);
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);

    // 2. Rename at cap (403) -> DELETE old -> POST new
    atCapForNewName = true;
    calls.length = 0;
    await act(async () => {
      const res = await result.current.renameScreen("scr-1", "Bộ lọc A Mới");
      expect(res.ok).toBe(true);
    });
    expect(calls.some((c) => c.method === "DELETE" && c.url.endsWith("/scr-1"))).toBe(true);
    expect(serverScreensState[0]?.name).toBe("Bộ lọc A Mới");

    // 3. Rename at cap where second POST fails -> rolls back original screen!
    const currentId = serverScreensState[0]!.screen_id;
    failSecondRenamePost = true;
    await act(async () => {
      const res = await result.current.renameScreen(currentId, "Tên Bị Lỗi");
      expect(res.ok).toBe(false);
    });
    expect(serverScreensState.some((s) => s.name === "Bộ lọc A Mới")).toBe(true);

    // 4. Pending guest local screen sync + error alert rendering in ScreenerSavedBar
    expect(result.current.pendingLocalScreens).toHaveLength(1);
    atCapForNewName = false;

    const onSyncSpy = vi.fn(async () => result.current.syncLocalScreens());
    render(
      <ScreenerSavedBar
        savedScreens={result.current.screens}
        editingScreenId={null}
        setEditingScreenId={vi.fn()}
        editingNameDraft=""
        setEditingNameDraft={vi.fn()}
        saveFormOpen={false}
        setSaveFormOpen={vi.fn()}
        saveNameDraft=""
        setSaveNameDraft={vi.fn()}
        saveFeedback={null}
        setSaveFeedback={vi.fn()}
        onApplyPreset={vi.fn()}
        onSaveCurrentScreen={vi.fn()}
        onRenameSubmit={vi.fn()}
        error="Không thể tải bộ lọc đã lưu."
        pendingLocalCount={result.current.pendingLocalScreens.length}
        onSyncLocal={onSyncSpy}
      />,
    );

    expect(screen.getByRole("alert").textContent).toContain("Không thể tải bộ lọc đã lưu.");
    const syncBtn = screen.getByRole("button", { name: /Đồng bộ 1 bộ lọc từ trình duyệt/i });
    await act(async () => {
      fireEvent.click(syncBtn);
    });
    expect(onSyncSpy).toHaveBeenCalledTimes(1);
    expect(getSavedScreensSnapshot()).toHaveLength(0);
  });

  it("computes pendingLocalTickers across ALL server watchlists and supports renaming a watchlist (C15, C24)", async () => {
    addWatchlistTicker("HPG");
    addWatchlistTicker("FPT");
    addWatchlistTicker("VNM");

    const patchCalls: Array<{ url: string; body: unknown }> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.startsWith("/api/v3/auth/session")) {
        return new Response(
          JSON.stringify({
            authenticated: true,
            auth_configured: true,
            user: {
              user_id: "00000000-0000-0000-0000-000000000042",
              email: "user@finintel.vn",
              display_name: "User",
              role: "RESEARCHER",
              consents: [],
              active_sessions_count: 1,
              created_at: "2026-01-01T00:00:00Z",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url === "/api/v3/workspace/watchlists" && method === "GET") {
        return new Response(
          JSON.stringify({
            watchlists: [
              {
                watchlist_id: "wl-1",
                name: "Danh mục Thép",
                is_default: true,
                items: ["HPG"],
                created_at: "2026-12-01T00:00:00Z",
                updated_at: "2026-12-01T00:00:00Z",
              },
              {
                watchlist_id: "wl-2",
                name: "Danh mục CNTT",
                is_default: false,
                items: ["FPT"],
                created_at: "2026-12-02T00:00:00Z",
                updated_at: "2026-12-02T00:00:00Z",
              },
            ],
            limits: { max_watchlists: 5, max_items_per_watchlist: 50 },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.startsWith("/api/v3/workspace/watchlists/") && method === "PATCH") {
        const body = JSON.parse(String(init?.body ?? "{}"));
        patchCalls.push({ url, body });
        return new Response(
          JSON.stringify({
            watchlist_id: "wl-1",
            name: (body as { name: string }).name,
            is_default: true,
            items: ["HPG"],
            created_at: "2026-12-01T00:00:00Z",
            updated_at: "2026-12-09T00:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    });
    vi.stubGlobal("fetch", fetchMock);

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <WatchlistPage />
      </QueryClientProvider>,
    );

    // Only VNM is absent across wl-1 (HPG) + wl-2 (FPT) -> "Đồng bộ 1 mã từ trình duyệt"
    expect(
      await screen.findByRole("button", { name: /Đồng bộ 1 mã từ trình duyệt/i }),
    ).toBeTruthy();

    // Click rename button on active watchlist
    fireEvent.click(screen.getByRole("button", { name: /Đổi tên danh mục Danh mục Thép/i }));
    const renameInput = screen.getByLabelText(/Tên mới cho danh mục theo dõi/i);
    fireEvent.change(renameInput, { target: { value: "Thép & Kim loại" } });
    fireEvent.submit(renameInput.closest("form")!);

    await waitFor(() => {
      expect(patchCalls).toEqual([
        {
          url: "/api/v3/workspace/watchlists/wl-1",
          body: { name: "Thép & Kim loại" },
        },
      ]);
    });
  });
});
