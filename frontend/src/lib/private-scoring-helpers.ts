export interface PrivateStressShockPayload {
  interest_rate_shock_bps: number;
  revenue_shock_pct: number;
}

/**
 * Parse Private Scoring stress-test inputs while preserving explicit zero (0)
 * values instead of coercing them to defaults via ``||``.
 */
export function parsePrivateStressShockInputs(
  rateShockBps: string,
  revShockPct: string,
): PrivateStressShockPayload {
  const parsedRate = Number.parseFloat(rateShockBps);
  const parsedRev = Number.parseFloat(revShockPct);
  const rateVal = Number.isFinite(parsedRate) ? (parsedRate === 0 ? 0 : parsedRate) : 200;
  const revPctRaw = (Number.isFinite(parsedRev) ? parsedRev : -15) / 100;
  return {
    interest_rate_shock_bps: rateVal,
    revenue_shock_pct: revPctRaw === 0 ? 0 : revPctRaw,
  };
}
