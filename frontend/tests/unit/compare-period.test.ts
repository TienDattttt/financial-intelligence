import { describe, expect, it } from "vitest";
import { selectExactPeriodRow } from "@/lib/domain-labels";

describe("financial period selection for comparisons and reports", () => {
  const q2 = { period_end_date: "2026-06-30", risk_tier: "R1" };
  const q3 = { period_end_date: "2026-09-30", risk_tier: "R3" };

  it("shows missing data for a peer that reported only in the prior quarter", () => {
    expect(selectExactPeriodRow([q2], q3.period_end_date)).toBeNull();
    expect(selectExactPeriodRow([q3, q2], q3.period_end_date)).toBe(q3);
  });

  it("requires an explicit date even when rows are available", () => {
    expect(selectExactPeriodRow([q3], null)).toBeNull();
    expect(selectExactPeriodRow(undefined, q3.period_end_date)).toBeNull();
  });
});
