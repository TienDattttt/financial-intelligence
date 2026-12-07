// @vitest-environment jsdom
import * as React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { FinancialsTab } from "@/components/company/FinancialsTab";
import { DEFAULT_STATEMENTS_PERIODS_LIMIT } from "@/hooks/use-prefetch";
import { ApiError, apiClient } from "@/lib/api-client";

describe("FinancialsTab C-12 statements cap and 403 messaging", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("defaults statements prefetch and UI cap within the C-12 interactive limit (<= 8 periods)", () => {
    expect(DEFAULT_STATEMENTS_PERIODS_LIMIT).toBe(8);
  });

  it("only offers period options within the C-12 interactive cap (4 and 8 periods)", () => {
    render(
      <FinancialsTab
        statementType="INCOME_STATEMENT"
        onChangeStatementType={vi.fn()}
        periodType="QUARTER"
        periodsLimit={DEFAULT_STATEMENTS_PERIODS_LIMIT}
        onChangePeriodsLimit={vi.fn()}
        isLoading={false}
        isError={false}
        onRetry={vi.fn()}
        data={undefined}
        compact={false}
      />,
    );

    const select = screen.getByLabelText("Số kỳ báo cáo hiển thị") as HTMLSelectElement;
    const optionValues = Array.from(select.options).map((opt) => Number(opt.value));
    expect(optionValues).toEqual([4, 8]);
    expect(Math.max(...optionValues)).toBeLessThanOrEqual(8);
    expect(select.value).toBe("8");
  });

  it("does not display the legacy footnote consent message on generic 403 responses", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "" }), {
        status: 403,
        headers: { "Content-Type": "application/json" },
      }),
    );

    let caught: unknown;
    try {
      await apiClient.getCompanyStatements("HPG", { periods_limit: 12 });
    } catch (err) {
      caught = err;
    }

    expect(caught).toBeInstanceOf(ApiError);
    expect((caught as ApiError).status).toBe(403);
    expect((caught as ApiError).message).not.toContain("đồng ý đối chiếu thuyết minh");
    expect((caught as ApiError).message).not.toContain("/profile");
  });
});
