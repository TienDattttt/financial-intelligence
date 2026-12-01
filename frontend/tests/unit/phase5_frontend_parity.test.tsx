// @vitest-environment jsdom
import * as React from "react";
import fs from "node:fs";
import path from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useSavedScreensWorkspace } from "@/hooks/use-auth-workspace";
import {
  apiClient,
  getPinnedSnapshotId,
  resetObservedSnapshotRegistryForTests,
} from "@/lib/api-client";
import { parsePrivateStressShockInputs } from "@/lib/private-scoring-helpers";

function SavedScreensHarness() {
  const ws = useSavedScreensWorkspace();
  return (
    <div>
      <span data-testid="mode">{ws.isAuthenticated ? "auth" : "guest"}</span>
      <span data-testid="ready">{String(ws.isReady)}</span>
      <span data-testid="names">{ws.screens.map((s) => `${s.id}:${s.name}`).join(",")}</span>
      <button
        type="button"
        onClick={() => void ws.saveScreen("R5 Screen", { risk_tiers: ["R5"] })}
      >
        save
      </button>
      <button
        type="button"
        onClick={() => void ws.renameScreen("srv-1", "R5 Renamed")}
      >
        rename
      </button>
      <button type="button" onClick={() => void ws.deleteScreen("srv-1")}>
        delete
      </button>
    </div>
  );
}

describe("Phase 5 T5.2 Frontend UX, Workspace Sync & Pinning Parity", () => {
  beforeEach(() => {
    resetObservedSnapshotRegistryForTests();
    try {
      window.localStorage?.clear?.();
    } catch {
      // Ignore storage unavailable
    }
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    resetObservedSnapshotRegistryForTests();
  });

  it("preserves explicit 0 shock inputs on Private Scoring instead of coercing to defaults", () => {
    expect(parsePrivateStressShockInputs("0", "0")).toEqual({
      interest_rate_shock_bps: 0,
      revenue_shock_pct: 0,
    });
    expect(parsePrivateStressShockInputs("0.0", "-0")).toEqual({
      interest_rate_shock_bps: 0,
      revenue_shock_pct: 0,
    });
    expect(parsePrivateStressShockInputs("-150", "-20")).toEqual({
      interest_rate_shock_bps: -150,
      revenue_shock_pct: -0.2,
    });
    expect(parsePrivateStressShockInputs("", "abc")).toEqual({
      interest_rate_shock_bps: 200,
      revenue_shock_pct: -0.15,
    });
  });

  it("sends X-Pin-Snapshot-ID on analytical reads while allowing health and meta-periods to observe rollovers", async () => {
    const captured: Array<{ url: string; pin: string | null }> = [];
    let currentSnap = "snap_fe_001";

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const headers = new Headers(init?.headers);
        captured.push({ url, pin: headers.get("X-Pin-Snapshot-ID") });

        const body = url.includes("/health")
          ? { status: "ok", active_snapshot_id: currentSnap, storage_backend: "ducklake" }
          : url.includes("/meta/periods")
            ? {
                snapshot_id: currentSnap,
                published_at: "2026-04-01T00:00:00Z",
                available_periods: {},
                sectors_level2: [],
              }
            : url.includes("/market-overlay")
              ? {
                  snapshot_id: currentSnap,
                  issuer_id: "ISS_FPT",
                  ticker: "FPT",
                  as_of: "2025-12-31",
                  latest_valuation: null,
                  price_series: [],
                  model_markers: [],
                  regulatory_markers: [],
                  earliest_warning_summary: null,
                }
              : {
                  snapshot_id: currentSnap,
                  published_at: "2026-04-01T00:00:00Z",
                  storage_backend: "ducklake",
                  total_issuers: 10,
                  total_ratio_periods: 40,
                  pass_periods: 39,
                  warning_periods: 1,
                  quarantined_rows: 0,
                };
        return new Response(JSON.stringify(body), {
          status: 200,
          headers: {
            "Content-Type": "application/json",
            "X-Snapshot-ID": currentSnap,
          },
        });
      }),
    );

    await apiClient.getHealth();
    expect(captured[0].pin).toBeNull();
    expect(getPinnedSnapshotId()).toBe("snap_fe_001");

    await apiClient.getSnapshotOverview();
    expect(captured[1].pin).toBe("snap_fe_001");

    await apiClient.getCompanyMarketOverlay("FPT", "CONSOLIDATED", "2025-12-31");
    expect(captured[2].url).toContain("as_of=2025-12-31");
    expect(captured[2].pin).toBe("snap_fe_001");

    currentSnap = "snap_fe_002";
    await apiClient.getMetaPeriods();
    expect(captured[3].pin).toBeNull();
    expect(getPinnedSnapshotId()).toBe("snap_fe_002");

    await apiClient.getSnapshotOverview();
    expect(captured[4].pin).toBe("snap_fe_002");
  });

  it("syncs screener saved screens with /api/v3/workspace/saved-screens when authenticated", async () => {
    let screens: Array<{
      screen_id: string;
      name: string;
      filters_json: Record<string, unknown>;
      created_at: string;
      updated_at: string;
    }> = [
      {
        screen_id: "srv-1",
        name: "Initial Screen",
        filters_json: { risk_tiers: ["R4"] },
        created_at: "2026-04-01T00:00:00Z",
        updated_at: "2026-04-01T00:00:00Z",
      },
    ];
    const opsLog: string[] = [];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = (init?.method ?? "GET").toUpperCase();
        opsLog.push(`${method} ${url}`);
        if (url.endsWith("/api/v3/auth/session")) {
          return new Response(
            JSON.stringify({ authenticated: true, role: "USER" }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.endsWith("/api/v3/workspace/saved-screens") && method === "GET") {
          return new Response(JSON.stringify({ screens }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.endsWith("/api/v3/workspace/saved-screens") && method === "POST") {
          const payload = JSON.parse(String(init?.body ?? "{}")) as {
            name: string;
            filters_json: Record<string, unknown>;
          };
          const created = {
            screen_id: `srv-${screens.length + 1}`,
            name: payload.name,
            filters_json: payload.filters_json,
            created_at: "2026-04-02T00:00:00Z",
            updated_at: "2026-04-02T00:00:00Z",
          };
          screens = [created, ...screens];
          return new Response(JSON.stringify(created), {
            status: 201,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.includes("/api/v3/workspace/saved-screens/") && method === "DELETE") {
          const id = url.split("/").pop() ?? "";
          screens = screens.filter((s) => s.screen_id !== id);
          return new Response(JSON.stringify({ status: "DELETED", id }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response("{}", { status: 404 });
      }),
    );

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={client}>
        <SavedScreensHarness />
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("mode").textContent).toBe("auth");
      expect(screen.getByTestId("names").textContent).toBe("srv-1:Initial Screen");
    });

    await act(async () => {
      screen.getByText("save").click();
    });
    await waitFor(() => {
      expect(screen.getByTestId("names").textContent).toContain("srv-2:R5 Screen");
    });

    await act(async () => {
      screen.getByText("rename").click();
    });
    await waitFor(() => {
      expect(screen.getByTestId("names").textContent).toContain("R5 Renamed");
      expect(screen.getByTestId("names").textContent).not.toContain("srv-1:");
    });

    expect(opsLog).toContain("POST /api/v3/workspace/saved-screens");
    expect(opsLog).toContain("DELETE /api/v3/workspace/saved-screens/srv-1");
  });

  it("wires Home watchlist, Company historical overlay as_of, and 60s alert polling in source", () => {
    const root = path.resolve(process.cwd(), "src");
    const homeSrc = fs.readFileSync(path.join(root, "app/page.tsx"), "utf8");
    const companySrc = fs.readFileSync(
      path.join(root, "app/companies/[ticker]/page.tsx"),
      "utf8",
    );
    const alertsSrc = fs.readFileSync(path.join(root, "hooks/use-alerts.ts"), "utf8");

    expect(homeSrc).toContain("useWatchlistWorkspace");
    expect(homeSrc).not.toContain("addWatchlistTicker");
    expect(companySrc).toMatch(
      /useCompanyMarketOverlay\(\s*ticker,\s*statementScope,\s*querySnapshotKey,\s*queryPeriodEndDate/,
    );
    expect(alertsSrc).toContain("refetchInterval: 60_000");
  });
});
