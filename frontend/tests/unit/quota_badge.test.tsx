// @vitest-environment jsdom
import * as React from "react";
import fs from "node:fs";
import path from "node:path";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  QuotaBadge,
  deriveQuotaGateState,
  formatQuotaResetTimeVi,
} from "@/components/quota/QuotaBadge";
import { authApi } from "@/lib/auth-api";
import type { MyQuotaResponse } from "@/types/api";

const FRONTEND_ROOT = path.resolve(__dirname, "../..");

function makeQuota(overrides?: Partial<MyQuotaResponse>): MyQuotaResponse {
  return {
    authenticated: true,
    role: "USER",
    quota_date: "2026-11-27",
    timezone: "Asia/Ho_Chi_Minh",
    reset_at: "2026-11-27T17:00:00Z", // 2026-11-28 00:00 Asia/Ho_Chi_Minh
    meters: [
      {
        meter: "xlsx_export",
        used: 2,
        limit: 10,
        remaining: 8,
        unlimited: false,
        reset_at: "2026-11-27T17:00:00Z",
      },
      {
        meter: "api_call",
        used: 5,
        limit: 100,
        remaining: 95,
        unlimited: false,
        reset_at: "2026-11-27T17:00:00Z",
      },
    ],
    ...overrides,
  };
}

describe("V3-21 QuotaBadge Active Meter Wiring", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("formats reset_at in Asia/Ho_Chi_Minh and derives gate states accurately", () => {
    expect(formatQuotaResetTimeVi("2026-11-27T17:00:00Z")).toBe("00:00 (UTC+7)");
    const normal = deriveQuotaGateState(makeQuota());
    expect(normal.blocked).toBe(false);
    expect(normal.remaining).toBe(8);
    expect(normal.limit).toBe(10);

    const exhausted = deriveQuotaGateState(
      makeQuota({
        meters: [
          {
            meter: "xlsx_export",
            used: 10,
            limit: 10,
            remaining: 0,
            unlimited: false,
            reset_at: "2026-11-27T17:00:00Z",
          },
        ],
      }),
    );
    expect(exhausted.isExhausted).toBe(true);
    expect(exhausted.blocked).toBe(true);
  });

  it("renders remaining quota, exhausted banner, unlimited, and guest states", () => {
    const { rerender } = render(<QuotaBadge quota={makeQuota()} />);
    expect(screen.getByText("8/10")).toBeTruthy();
    expect(screen.getByText(/00:00 \(UTC\+7\)/)).toBeTruthy();

    rerender(
      <QuotaBadge
        quota={makeQuota({
          meters: [
            {
              meter: "xlsx_export",
              used: 10,
              limit: 10,
              remaining: 0,
              unlimited: false,
              reset_at: "2026-11-27T17:00:00Z",
            },
          ],
        })}
      />,
    );
    expect(screen.getByText(/Đã dùng hết/)).toBeTruthy();
    expect(screen.getByText("10/10")).toBeTruthy();

    rerender(
      <QuotaBadge
        quota={makeQuota({
          role: "INTERNAL_OPS",
          meters: [
            {
              meter: "xlsx_export",
              used: 0,
              limit: null,
              remaining: null,
              unlimited: true,
              reset_at: "2026-11-27T17:00:00Z",
            },
          ],
        })}
      />,
    );
    expect(screen.getByText(/Không giới hạn/)).toBeTruthy();

    rerender(
      <QuotaBadge
        quota={makeQuota({
          authenticated: false,
          role: "ANONYMOUS",
          meters: [],
        })}
      />,
    );
    const loginLink = screen.getByRole("link", { name: /Đăng nhập/i });
    expect(loginLink.getAttribute("href")).toBe("/auth/login");
  });

  it("authApi.getMyQuota sends credentials: include and enforces ND 88/2014 + Anti-AI-Slop rules", async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify(makeQuota()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const quota = await authApi.getMyQuota();
    expect(quota.role).toBe("USER");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v3/quota/me",
      expect.objectContaining({ credentials: "include" }),
    );

    const quotaBadgeSrc = fs.readFileSync(
      path.join(FRONTEND_ROOT, "src/components/quota/QuotaBadge.tsx"),
      "utf8",
    );
    expect(quotaBadgeSrc).not.toMatch(/tín nhiệm|✨|AI-Powered|backdrop-blur/i);
  });
});
