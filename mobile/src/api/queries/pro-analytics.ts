import { useMemo } from "react";
import { useQueries, type UseQueryResult } from "@tanstack/react-query";

import { ApiError, apiRequest } from "@/api/client";
import {
  useGlobalContext,
  type PeriodType,
  type StatementScope,
} from "@/context/global-context";
import { isExcludedCorporateEntity } from "@/screens/company/company-dossier-utils";
import type { components } from "@/types/api.generated";
import {
  buildCompanyBenchmarksSummaryQueryKey,
  buildCompanyProfileQueryKey,
  fetchCompanyBenchmarksSummary,
  fetchCompanyProfile,
  isValidCompanyTicker,
  normalizeCompanyTicker,
  resolveProfilePeriodView,
  useCompanySuggestedPeersQuery,
  type CompanyBenchmarksSummaryResponse,
  type CompanyProfileResponse,
} from "./company";

type Schemas = components["schemas"];

export type StressScenarioRequest = Schemas["StressScenarioRequest"];
export type StressTestResponse = Schemas["StressTestResponse"];
export type StressIssuerItem = Schemas["StressIssuerItem"];
export type StressSectorSummaryItem = Schemas["StressSectorSummaryItem"];

export const MIN_COMPARE_TICKERS = 2;
export const MAX_COMPARE_TICKERS = 5;
export const STRESS_DEBOUNCE_MS = 280;

export interface StressUiShocks {
  readonly revenuePct: number;
  readonly grossMarginPp: number;
  readonly interestRateBps: number;
  readonly fxDepreciationPct: number;
}

export const DEFAULT_STRESS_SHOCKS: StressUiShocks = {
  revenuePct: 0,
  grossMarginPp: 0,
  interestRateBps: 0,
  fxDepreciationPct: 0,
};

export interface StressShockControlBounds {
  readonly uiMin: number;
  readonly uiMax: number;
  readonly step: number;
  readonly unit: string;
  readonly decimalMin: number;
  readonly decimalMax: number;
}

export const STRESS_SHOCK_BOUNDS: Record<keyof StressUiShocks, StressShockControlBounds> = {
  revenuePct: {
    uiMin: -80,
    uiMax: 50,
    step: 5,
    unit: "%",
    decimalMin: -0.8,
    decimalMax: 0.5,
  },
  grossMarginPp: {
    uiMin: -50,
    uiMax: 20,
    step: 1,
    unit: "đ%",
    decimalMin: -0.5,
    decimalMax: 0.2,
  },
  interestRateBps: {
    uiMin: -500,
    uiMax: 1500,
    step: 25,
    unit: "bps",
    decimalMin: -500,
    decimalMax: 1500,
  },
  fxDepreciationPct: {
    uiMin: -30,
    uiMax: 50,
    step: 5,
    unit: "%",
    decimalMin: -0.3,
    decimalMax: 0.5,
  },
};

export interface StressPresetDef {
  readonly id: string;
  readonly label: string;
  readonly scenarioName: string;
  readonly shocks: StressUiShocks;
}

export const STRESS_PRESETS: readonly StressPresetDef[] = [
  {
    id: "baseline",
    label: "Cơ sở (0)",
    scenarioName: "Cơ sở (Không sốc)",
    shocks: DEFAULT_STRESS_SHOCKS,
  },
  {
    id: "mild",
    label: "Sốc nhẹ",
    scenarioName: "Cú sốc nhẹ doanh thu & lãi suất",
    shocks: {
      revenuePct: -10,
      grossMarginPp: -2,
      interestRateBps: 150,
      fxDepreciationPct: 0,
    },
  },
  {
    id: "rate-fx",
    label: "Lãi suất & Cầu",
    scenarioName: "Căng thẳng lãi suất & cầu",
    shocks: {
      revenuePct: -15,
      grossMarginPp: -3,
      interestRateBps: 400,
      fxDepreciationPct: 0,
    },
  },
  {
    id: "severe",
    label: "Suy giảm sâu",
    scenarioName: "Kịch bản suy giảm sâu",
    shocks: {
      revenuePct: -30,
      grossMarginPp: -6,
      interestRateBps: 600,
      fxDepreciationPct: 0,
    },
  },
];

/**
 * Parses route `?tickers=DGC,HPG,...` into 0..5 unique valid uppercase tickers.
 */
export function parseCompareTickers(
  raw: string | readonly string[] | null | undefined,
): string[] {
  if (!raw) return [];
  const joined = typeof raw === "string" ? raw : raw.join(",");
  const parts = joined.split(/[\s,;]+/);
  const result: string[] = [];
  const seen = new Set<string>();

  for (const part of parts) {
    const normalized = normalizeCompanyTicker(part);
    if (!normalized || !isValidCompanyTicker(normalized)) {
      continue;
    }
    if (seen.has(normalized)) {
      continue;
    }
    seen.add(normalized);
    result.push(normalized);
    if (result.length >= MAX_COMPARE_TICKERS) {
      break;
    }
  }
  return result;
}

function clampNumber(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.min(max, Math.max(min, value));
}

function toBoundedDecimal(
  percentValue: number,
  decimalMin: number,
  decimalMax: number,
): number {
  const safePercent = Number.isFinite(percentValue) ? percentValue : 0;
  const rawDecimal = Number((safePercent / 100).toFixed(4));
  const clamped = Math.min(decimalMax, Math.max(decimalMin, rawDecimal));
  return Object.is(clamped, -0) ? 0 : clamped;
}

export function sanitizeReferenceIcrs(
  raw: Readonly<Record<string, number | null>> | null | undefined,
): Record<string, number | null> | null {
  if (!raw) return null;
  const cleaned: Record<string, number | null> = {};
  let hasEntries = false;
  for (const [key, val] of Object.entries(raw)) {
    const ticker = normalizeCompanyTicker(key);
    if (!isValidCompanyTicker(ticker)) continue;
    if (val === null) {
      cleaned[ticker] = null;
      hasEntries = true;
    } else if (typeof val === "number" && Number.isFinite(val)) {
      cleaned[ticker] = val;
      hasEntries = true;
    }
  }
  return hasEntries ? cleaned : null;
}

export function clampStressUiShocks(shocks: StressUiShocks): StressUiShocks {
  return {
    revenuePct: Math.round(
      clampNumber(
        shocks.revenuePct,
        STRESS_SHOCK_BOUNDS.revenuePct.uiMin,
        STRESS_SHOCK_BOUNDS.revenuePct.uiMax,
      ),
    ),
    grossMarginPp: Math.round(
      clampNumber(
        shocks.grossMarginPp,
        STRESS_SHOCK_BOUNDS.grossMarginPp.uiMin,
        STRESS_SHOCK_BOUNDS.grossMarginPp.uiMax,
      ),
    ),
    interestRateBps: Math.round(
      clampNumber(
        shocks.interestRateBps,
        STRESS_SHOCK_BOUNDS.interestRateBps.uiMin,
        STRESS_SHOCK_BOUNDS.interestRateBps.uiMax,
      ),
    ),
    fxDepreciationPct: Math.round(
      clampNumber(
        shocks.fxDepreciationPct,
        STRESS_SHOCK_BOUNDS.fxDepreciationPct.uiMin,
        STRESS_SHOCK_BOUNDS.fxDepreciationPct.uiMax,
      ),
    ),
  };
}

export function buildStressScenarioRequest(
  shocks: StressUiShocks,
  opts: {
    readonly scope: StatementScope;
    readonly periodType: PeriodType;
    readonly periodEndDate?: string | null;
    readonly scenarioName?: string;
    readonly referenceIcrs?: Readonly<Record<string, number | null>> | null;
    readonly topN?: number;
  },
): StressScenarioRequest {
  const safeName = (opts.scenarioName ?? "Custom Stress").trim().slice(0, 120) || "Custom Stress";
  const sanitizedRef = sanitizeReferenceIcrs(opts.referenceIcrs);
  const clampedTopN = Math.min(200, Math.max(1, Math.round(opts.topN ?? 50)));

  return {
    scenario_name: safeName,
    statement_scope: opts.scope,
    period_type: opts.periodType,
    period_end_date: opts.periodEndDate?.trim() || null,
    revenue_shock_pct: toBoundedDecimal(
      shocks.revenuePct,
      STRESS_SHOCK_BOUNDS.revenuePct.decimalMin,
      STRESS_SHOCK_BOUNDS.revenuePct.decimalMax,
    ),
    gross_margin_shock_pp: toBoundedDecimal(
      shocks.grossMarginPp,
      STRESS_SHOCK_BOUNDS.grossMarginPp.decimalMin,
      STRESS_SHOCK_BOUNDS.grossMarginPp.decimalMax,
    ),
    interest_rate_shock_bps: Math.round(
      clampNumber(
        shocks.interestRateBps,
        STRESS_SHOCK_BOUNDS.interestRateBps.decimalMin,
        STRESS_SHOCK_BOUNDS.interestRateBps.decimalMax,
      ),
    ),
    dso_shock_days: 0,
    dio_shock_days: 0,
    fx_depreciation_pct: toBoundedDecimal(
      shocks.fxDepreciationPct,
      STRESS_SHOCK_BOUNDS.fxDepreciationPct.decimalMin,
      STRESS_SHOCK_BOUNDS.fxDepreciationPct.decimalMax,
    ),
    top_n: clampedTopN,
    reference_icrs: sanitizedRef,
  };
}

export function isAbortError(err: unknown): boolean {
  if (!err || typeof err !== "object") return false;
  if (err instanceof Error && err.name === "AbortError") {
    return true;
  }
  const maybeNamed = err as { readonly name?: unknown; readonly message?: unknown };
  if (maybeNamed.name === "AbortError") {
    return true;
  }
  if (err instanceof ApiError && err.status === 0 && /abort/i.test(err.message)) {
    return true;
  }
  return false;
}

/**
 * Executes `POST /api/v1/stress-test` with caller `AbortSignal` for single-flight cancellation.
 */
export async function runStressTest(
  requestBody: StressScenarioRequest,
  options?: { readonly signal?: AbortSignal },
): Promise<StressTestResponse> {
  return apiRequest<StressTestResponse>("/api/v1/stress-test", {
    method: "POST",
    body: JSON.stringify(requestBody),
    signal: options?.signal,
  });
}

export interface CompareCompanyBundle {
  readonly ticker: string;
  readonly profileQuery: UseQueryResult<CompanyProfileResponse>;
  readonly summaryQuery: UseQueryResult<CompanyBenchmarksSummaryResponse>;
}

/**
 * Parallel TanStack `useQueries` batch fetching `/profile` and `/benchmarks/summary`
 * for 2–5 compared tickers using canonical `company.ts` query keys & AbortSignal.
 */
export function useCompareCompaniesQueries(tickers: readonly string[]) {
  const ctx = useGlobalContext();
  const periodView = resolveProfilePeriodView(ctx.periodType);

  const normalizedTickers = useMemo(
    () => parseCompareTickers(tickers),
    [tickers],
  );

  const profileQueries = useQueries({
    queries: normalizedTickers.map((ticker) => ({
      queryKey: buildCompanyProfileQueryKey(ticker, ctx.scope, periodView),
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        fetchCompanyProfile(ticker, { scope: ctx.scope, periodView }, signal),
      staleTime: 60_000,
      enabled: isValidCompanyTicker(ticker),
    })),
  });

  const summaryQueries = useQueries({
    queries: normalizedTickers.map((ticker, idx) => {
      const resolvedProfile = profileQueries[idx]?.data;
      const isExcluded = isExcludedCorporateEntity(ticker, resolvedProfile);
      return {
        queryKey: buildCompanyBenchmarksSummaryQueryKey(
          ticker,
          ctx.scope,
          ctx.periodType,
          ctx.periodEndDate,
          null,
        ),
        queryFn: ({ signal }: { signal: AbortSignal }) =>
          fetchCompanyBenchmarksSummary(
            ticker,
            {
              scope: ctx.scope,
              periodType: ctx.periodType,
              periodEndDate: ctx.periodEndDate,
            },
            signal,
          ),
        staleTime: 60_000,
        enabled: isValidCompanyTicker(ticker) && Boolean(resolvedProfile) && !isExcluded,
      };
    }),
  });

  const entries = useMemo<readonly CompareCompanyBundle[]>(
    () =>
      normalizedTickers.map((ticker, idx) => ({
        ticker,
        profileQuery: profileQueries[idx] as UseQueryResult<CompanyProfileResponse>,
        summaryQuery: summaryQueries[idx] as UseQueryResult<CompanyBenchmarksSummaryResponse>,
      })),
    [normalizedTickers, profileQueries, summaryQueries],
  );

  const isInitialLoading = entries.some(
    (entry) =>
      (entry.profileQuery.isLoading && !entry.profileQuery.data) ||
      (entry.summaryQuery.isLoading && !entry.summaryQuery.data),
  );

  const isFetching = entries.some(
    (entry) => entry.profileQuery.isFetching || entry.summaryQuery.isFetching,
  );

  const firstError =
    entries.find((entry) => entry.profileQuery.isError)?.profileQuery.error ??
    entries.find((entry) => entry.summaryQuery.isError)?.summaryQuery.error ??
    null;

  const refetchAll = async () => {
    await Promise.all(
      entries.flatMap((entry) => {
        const isEligible =
          Boolean(entry.profileQuery.data) &&
          !isExcludedCorporateEntity(entry.ticker, entry.profileQuery.data);
        return isEligible
          ? [entry.profileQuery.refetch(), entry.summaryQuery.refetch()]
          : [entry.profileQuery.refetch()];
      }),
    );
  };

  return {
    tickers: normalizedTickers,
    entries,
    isInitialLoading,
    isFetching,
    firstError,
    refetchAll,
  };
}

export function useCompareSuggestedPeers(
  primaryTicker: string | undefined,
  options?: { readonly enabled?: boolean },
) {
  return useCompanySuggestedPeersQuery(primaryTicker ?? "", {
    limit: 8,
    enabled: isValidCompanyTicker(primaryTicker) && (options?.enabled ?? true),
  });
}
