import { describe, expect, it } from "vitest";
import { buildDefaultScreenerPrefetchParams } from "@/hooks/use-prefetch";

describe("use-prefetch default screener params", () => {
  it("builds canonical default screener params matching /screener initial query", () => {
    const params = buildDefaultScreenerPrefetchParams({
      statementScope: "CONSOLIDATED",
      periodType: "QUARTER",
      periodEndDate: null,
    });

    expect(params.statement_scope).toBe("CONSOLIDATED");
    expect(params.period_type).toBe("QUARTER");
    expect(params.limit).toBe(50);
    expect(params.offset).toBe(0);
    expect(params.sort_by).toBe("calibrated_distress_prob");
    expect(params.sort_dir).toBe("desc");
  });
});
