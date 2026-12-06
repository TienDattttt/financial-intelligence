import { useCallback, useEffect, useRef, useState } from "react";
import {
  useInfiniteQuery,
  type InfiniteData,
  type UseInfiniteQueryResult,
} from "@tanstack/react-query";

import { apiRequest } from "@/api/client";
import type { PeriodType, StatementScope } from "@/context/global-context";
import type { components, operations } from "@/types/api.generated";

type Schemas = components["schemas"];

export type ScreenerItem = Schemas["ScreenerItem"];
export type ScreenerResponse = Schemas["ScreenerResponse"];
export type ScreenerQueryParams = NonNullable<
  operations["screen_market_api_v1_screener_get"]["parameters"]["query"]
>;

export type ScreenerRiskTier = "R1" | "R2" | "R3" | "R4" | "R5";
export type ScreenerExchange = "HOSE" | "HNX" | "UPCOM";
export type ScreenerAltmanZone = "SAFE_ZONE" | "GREY_ZONE" | "DISTRESS_ZONE";
export type ScreenerBeneishFlag = NonNullable<ScreenerQueryParams["beneish_flag"]>;
export type ScreenerSortBy = NonNullable<ScreenerQueryParams["sort_by"]>;
export type ScreenerSortDir = NonNullable<ScreenerQueryParams["sort_dir"]>;

export interface ScreenerRouteFilterParams {
  readonly sector?: string | null;
  readonly exchange?: string | null;
  readonly q?: string | null;
  readonly altmanZone?: string | null;
  readonly beneishFlag?: string | null;
  readonly minFScore?: string | number | null;
  readonly riskTiers?: string | readonly string[] | null;
}

export const SCREENER_PAGE_LIMIT = 100;
export const SCREENER_MAX_BACKEND_LIMIT = 200;
export const SCREENER_SEARCH_MAX_LENGTH = 80;

export interface ScreenerFiltersState {
  readonly q: string;
  readonly icbCodeLevel2: string | null;
  readonly exchange: ScreenerExchange | null;
  readonly riskTiers: readonly ScreenerRiskTier[];
  readonly altmanZone: ScreenerAltmanZone | null;
  readonly beneishFlag: ScreenerBeneishFlag | null;
  readonly minFScore: number | null;
  readonly minRoePct: number | null;
  readonly maxRoePct: number | null;
  readonly minDebtToEquity: number | null;
  readonly maxDebtToEquity: number | null;
  readonly sortBy: ScreenerSortBy;
  readonly sortDir: ScreenerSortDir;
}

export const DEFAULT_SCREENER_FILTERS: ScreenerFiltersState = {
  q: "",
  icbCodeLevel2: null,
  exchange: null,
  riskTiers: [],
  altmanZone: null,
  beneishFlag: null,
  minFScore: null,
  minRoePct: null,
  maxRoePct: null,
  minDebtToEquity: null,
  maxDebtToEquity: null,
  sortBy: "calibrated_distress_prob",
  sortDir: "desc",
};

function normalizeSectorCode(raw: string | null | undefined): string | null {
  if (typeof raw !== "string") return null;
  const cleaned = raw.trim();
  return cleaned.length > 0 ? cleaned : null;
}

function normalizeRiskTiers(
  tiers: readonly ScreenerRiskTier[],
): ScreenerRiskTier[] {
  const unique = new Set<ScreenerRiskTier>();
  for (const tier of tiers) {
    if (tier === "R1" || tier === "R2" || tier === "R3" || tier === "R4" || tier === "R5") {
      unique.add(tier);
    }
  }
  return Array.from(unique).sort();
}

const VALID_EXCHANGES = new Set<ScreenerExchange>(["HOSE", "HNX", "UPCOM"]);
const VALID_ALTMAN_ZONES = new Set<ScreenerAltmanZone>([
  "SAFE_ZONE",
  "GREY_ZONE",
  "DISTRESS_ZONE",
]);
const VALID_BENEISH_FLAGS = new Set<ScreenerBeneishFlag>([
  "VALID",
  "HIGH_MANIPULATION_RISK_SCREEN",
  "MIXED_TAXONOMY",
  "MISSING_PRIOR_YEAR_BASE",
  "MISSING_DEPRECIATION_DIRECT_CF",
  "MISSING_OR_INVALID_INPUT",
]);

function parseRouteExchange(raw: string | null | undefined): ScreenerExchange | null {
  if (typeof raw !== "string") return null;
  const upper = raw.trim().toUpperCase() as ScreenerExchange;
  return VALID_EXCHANGES.has(upper) ? upper : null;
}

function parseRouteAltmanZone(raw: string | null | undefined): ScreenerAltmanZone | null {
  if (typeof raw !== "string") return null;
  const upper = raw.trim().toUpperCase() as ScreenerAltmanZone;
  return VALID_ALTMAN_ZONES.has(upper) ? upper : null;
}

function parseRouteBeneishFlag(raw: string | null | undefined): ScreenerBeneishFlag | null {
  if (typeof raw !== "string") return null;
  const upper = raw.trim().toUpperCase() as ScreenerBeneishFlag;
  return VALID_BENEISH_FLAGS.has(upper) ? upper : null;
}

function parseRouteMinFScore(raw: string | number | null | undefined): number | null {
  if (typeof raw === "number") {
    return Number.isFinite(raw) ? Math.min(9, Math.max(0, Math.trunc(raw))) : null;
  }
  if (typeof raw !== "string") return null;
  const cleaned = raw.trim();
  if (!cleaned) return null;
  const parsed = Number(cleaned);
  return Number.isFinite(parsed) ? Math.min(9, Math.max(0, Math.trunc(parsed))) : null;
}

function parseRouteRiskTiers(
  raw: string | readonly string[] | null | undefined,
): ScreenerRiskTier[] {
  if (!raw) return [];
  const rawTokens = Array.isArray(raw) ? raw : String(raw).split(",");
  const candidateTiers = rawTokens
    .map((item) => (typeof item === "string" ? item.trim().toUpperCase() : ""))
    .filter(Boolean) as ScreenerRiskTier[];
  return normalizeRiskTiers(candidateTiers);
}

export interface ParsedRouteFilters {
  readonly icbCodeLevel2: string | null;
  readonly exchange: ScreenerExchange | null;
  readonly q: string;
  readonly altmanZone: ScreenerAltmanZone | null;
  readonly beneishFlag: ScreenerBeneishFlag | null;
  readonly minFScore: number | null;
  readonly riskTiers: readonly ScreenerRiskTier[];
}

export function parseScreenerRouteFilters(
  input?: string | null | ScreenerRouteFilterParams,
): ParsedRouteFilters {
  if (typeof input === "string" || input === null || input === undefined) {
    return {
      icbCodeLevel2: normalizeSectorCode(input),
      exchange: null,
      q: "",
      altmanZone: null,
      beneishFlag: null,
      minFScore: null,
      riskTiers: [],
    };
  }

  const rawQ = typeof input.q === "string" ? input.q.trim().slice(0, SCREENER_SEARCH_MAX_LENGTH) : "";
  return {
    icbCodeLevel2: normalizeSectorCode(input.sector),
    exchange: parseRouteExchange(input.exchange),
    q: rawQ,
    altmanZone: parseRouteAltmanZone(input.altmanZone),
    beneishFlag: parseRouteBeneishFlag(input.beneishFlag),
    minFScore: parseRouteMinFScore(input.minFScore),
    riskTiers: parseRouteRiskTiers(input.riskTiers),
  };
}

function hasAnyParsedRouteFilter(parsed: ParsedRouteFilters): boolean {
  return Boolean(
    parsed.icbCodeLevel2 ||
      parsed.exchange ||
      parsed.q ||
      parsed.altmanZone ||
      parsed.beneishFlag ||
      parsed.minFScore !== null ||
      parsed.riskTiers.length > 0,
  );
}

function getRouteFiltersSignature(parsed: ParsedRouteFilters): string {
  return JSON.stringify({
    icbCodeLevel2: parsed.icbCodeLevel2,
    exchange: parsed.exchange,
    q: parsed.q,
    altmanZone: parsed.altmanZone,
    beneishFlag: parsed.beneishFlag,
    minFScore: parsed.minFScore,
    riskTiers: parsed.riskTiers,
  });
}

export function createInitialScreenerFilters(
  initialSectorOrParams?: string | null | ScreenerRouteFilterParams,
): ScreenerFiltersState {
  const parsed = parseScreenerRouteFilters(initialSectorOrParams);
  return {
    ...DEFAULT_SCREENER_FILTERS,
    icbCodeLevel2: parsed.icbCodeLevel2,
    exchange: parsed.exchange,
    q: parsed.q,
    altmanZone: parsed.altmanZone,
    beneishFlag: parsed.beneishFlag,
    minFScore: parsed.minFScore,
    riskTiers: [...parsed.riskTiers],
  };
}

export function countActiveScreenerFilters(filters: ScreenerFiltersState): number {
  let count = 0;
  if (normalizeSectorCode(filters.icbCodeLevel2)) count += 1;
  if (filters.exchange) count += 1;
  if (filters.riskTiers.length > 0) count += 1;
  if (filters.altmanZone) count += 1;
  if (filters.beneishFlag) count += 1;
  if (filters.minFScore !== null && Number.isFinite(filters.minFScore)) count += 1;
  if (filters.minRoePct !== null || filters.maxRoePct !== null) count += 1;
  if (filters.minDebtToEquity !== null || filters.maxDebtToEquity !== null) count += 1;
  return count;
}

export interface BuildScreenerQueryParamsInput {
  readonly scope: StatementScope;
  readonly periodType: PeriodType;
  readonly periodEndDate?: string | null;
  readonly filters: ScreenerFiltersState;
  readonly offset?: number;
  readonly limit?: number;
}

export function buildScreenerQueryParams({
  scope,
  periodType,
  periodEndDate = null,
  filters,
  offset = 0,
  limit = SCREENER_PAGE_LIMIT,
}: BuildScreenerQueryParamsInput): ScreenerQueryParams {
  const safeLimit = Math.min(
    Math.max(1, Math.trunc(Number.isFinite(limit) ? limit : SCREENER_PAGE_LIMIT)),
    SCREENER_MAX_BACKEND_LIMIT,
  );
  const safeOffset = Math.max(0, Math.trunc(Number.isFinite(offset) ? offset : 0));

  const params: ScreenerQueryParams = {
    statement_scope: scope,
    period_type: periodType,
    limit: safeLimit,
    offset: safeOffset,
    sort_by: filters.sortBy,
    sort_dir: filters.sortDir,
  };

  const cleanedDate = typeof periodEndDate === "string" ? periodEndDate.trim() : "";
  if (cleanedDate) {
    params.period_end_date = cleanedDate;
  }

  const cleanedQ = filters.q.trim().slice(0, SCREENER_SEARCH_MAX_LENGTH);
  if (cleanedQ) {
    params.q = cleanedQ;
  }

  const cleanedSector = normalizeSectorCode(filters.icbCodeLevel2);
  if (cleanedSector) {
    params.icb_code_level2 = cleanedSector;
  }

  if (filters.exchange) {
    params.exchange = filters.exchange;
  }

  const sortedTiers = normalizeRiskTiers(filters.riskTiers);
  if (sortedTiers.length > 0) {
    params.risk_tiers = sortedTiers.join(",");
  }

  if (filters.altmanZone) {
    params.altman_zone = filters.altmanZone;
  }

  if (filters.beneishFlag) {
    params.beneish_flag = filters.beneishFlag;
  }

  if (filters.minFScore !== null && Number.isFinite(filters.minFScore)) {
    params.min_f_score = Math.min(9, Math.max(0, Math.trunc(filters.minFScore)));
  }

  if (filters.minRoePct !== null && Number.isFinite(filters.minRoePct)) {
    params.min_roe_parent = filters.minRoePct / 100;
  }

  if (filters.maxRoePct !== null && Number.isFinite(filters.maxRoePct)) {
    params.max_roe_parent = filters.maxRoePct / 100;
  }

  if (filters.minDebtToEquity !== null && Number.isFinite(filters.minDebtToEquity)) {
    params.min_debt_to_equity = filters.minDebtToEquity;
  }

  if (filters.maxDebtToEquity !== null && Number.isFinite(filters.maxDebtToEquity)) {
    params.max_debt_to_equity = filters.maxDebtToEquity;
  }

  return params;
}

export function buildScreenerPath(params: ScreenerQueryParams): string {
  const search = new URLSearchParams();
  const entries = Object.entries(params).sort(([a], [b]) => a.localeCompare(b));
  for (const [key, value] of entries) {
    if (value === undefined || value === null || value === "") {
      continue;
    }
    search.set(key, String(value));
  }
  return `/api/v1/screener?${search.toString()}`;
}

export function buildScreenerQueryKey(
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate: string | null | undefined,
  filters: ScreenerFiltersState,
) {
  const normalizedTiers = normalizeRiskTiers(filters.riskTiers).join(",");
  return [
    "screener",
    scope,
    periodType,
    periodEndDate ?? "latest",
    {
      q: filters.q.trim().slice(0, SCREENER_SEARCH_MAX_LENGTH).toUpperCase(),
      sector: normalizeSectorCode(filters.icbCodeLevel2),
      exchange: filters.exchange,
      riskTiers: normalizedTiers,
      altmanZone: filters.altmanZone,
      beneishFlag: filters.beneishFlag,
      minFScore: filters.minFScore,
      minRoePct: filters.minRoePct,
      maxRoePct: filters.maxRoePct,
      minDebtToEquity: filters.minDebtToEquity,
      maxDebtToEquity: filters.maxDebtToEquity,
      sortBy: filters.sortBy,
      sortDir: filters.sortDir,
      limit: SCREENER_PAGE_LIMIT,
    },
  ] as const;
}

export async function fetchScreenerPage(
  params: ScreenerQueryParams,
  signal?: AbortSignal,
): Promise<ScreenerResponse> {
  return apiRequest<ScreenerResponse>(buildScreenerPath(params), { signal });
}

export interface UseInfiniteScreenerQueryParams {
  readonly scope: StatementScope;
  readonly periodType: PeriodType;
  readonly periodEndDate?: string | null;
  readonly filters: ScreenerFiltersState;
  readonly enabled?: boolean;
}

export function useInfiniteScreenerQuery({
  scope,
  periodType,
  periodEndDate = null,
  filters,
  enabled = true,
}: UseInfiniteScreenerQueryParams): UseInfiniteQueryResult<
  InfiniteData<ScreenerResponse, number>,
  Error
> {
  return useInfiniteQuery<
    ScreenerResponse,
    Error,
    InfiniteData<ScreenerResponse, number>,
    ReturnType<typeof buildScreenerQueryKey>,
    number
  >({
    queryKey: buildScreenerQueryKey(scope, periodType, periodEndDate, filters),
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) =>
      fetchScreenerPage(
        buildScreenerQueryParams({
          scope,
          periodType,
          periodEndDate,
          filters,
          offset: pageParam,
          limit: SCREENER_PAGE_LIMIT,
        }),
        signal,
      ),
    getNextPageParam: (lastPage) => {
      const nextOffset = lastPage.offset + lastPage.items.length;
      if (lastPage.items.length === 0 || nextOffset >= lastPage.total) {
        return undefined;
      }
      return nextOffset;
    },
    staleTime: 60_000,
    enabled,
  });
}

export interface UseScreenerFiltersResult {
  readonly filters: ScreenerFiltersState;
  readonly setSearchQuery: (q: string) => void;
  readonly applyFilters: (next: ScreenerFiltersState) => void;
  readonly resetFilters: () => void;
  readonly clearSector: () => void;
  readonly setSort: (sortBy: ScreenerSortBy, sortDir?: ScreenerSortDir) => void;
}

export function useScreenerFilters(
  initialSectorOrParams?: string | null | ScreenerRouteFilterParams,
  onClearSectorParam?: () => void,
  onClearRouteParams?: () => void,
): UseScreenerFiltersResult {
  const parsedRoute = parseScreenerRouteFilters(initialSectorOrParams);
  const routeSignature = getRouteFiltersSignature(parsedRoute);
  const [filters, setFilters] = useState<ScreenerFiltersState>(() =>
    createInitialScreenerFilters(initialSectorOrParams),
  );
  const prevRouteRef = useRef<{ signature: string; parsed: ParsedRouteFilters }>({
    signature: routeSignature,
    parsed: parsedRoute,
  });

  useEffect(() => {
    if (routeSignature === prevRouteRef.current.signature) {
      return;
    }
    const prevParsed = prevRouteRef.current.parsed;
    prevRouteRef.current = { signature: routeSignature, parsed: parsedRoute };

    if (hasAnyParsedRouteFilter(parsedRoute)) {
      setFilters({
        ...DEFAULT_SCREENER_FILTERS,
        icbCodeLevel2: parsedRoute.icbCodeLevel2,
        exchange: parsedRoute.exchange,
        q: parsedRoute.q,
        altmanZone: parsedRoute.altmanZone,
        beneishFlag: parsedRoute.beneishFlag,
        minFScore: parsedRoute.minFScore,
        riskTiers: [...parsedRoute.riskTiers],
      });
      return;
    }

    setFilters((curr) => ({
      ...curr,
      icbCodeLevel2:
        prevParsed.icbCodeLevel2 && curr.icbCodeLevel2 === prevParsed.icbCodeLevel2
          ? null
          : curr.icbCodeLevel2,
      exchange:
        prevParsed.exchange && curr.exchange === prevParsed.exchange
          ? null
          : curr.exchange,
      q: prevParsed.q && curr.q === prevParsed.q ? "" : curr.q,
      altmanZone:
        prevParsed.altmanZone && curr.altmanZone === prevParsed.altmanZone
          ? null
          : curr.altmanZone,
      beneishFlag:
        prevParsed.beneishFlag && curr.beneishFlag === prevParsed.beneishFlag
          ? null
          : curr.beneishFlag,
      minFScore:
        prevParsed.minFScore !== null && curr.minFScore === prevParsed.minFScore
          ? null
          : curr.minFScore,
      riskTiers:
        prevParsed.riskTiers.length > 0 &&
        curr.riskTiers.join(",") === prevParsed.riskTiers.join(",")
          ? []
          : curr.riskTiers,
    }));
  }, [parsedRoute, routeSignature]);

  const setSearchQuery = useCallback((q: string) => {
    const clamped = q.slice(0, SCREENER_SEARCH_MAX_LENGTH);
    setFilters((curr) => (curr.q === clamped ? curr : { ...curr, q: clamped }));
  }, []);

  const applyFilters = useCallback(
    (next: ScreenerFiltersState) => {
      const nextSector = normalizeSectorCode(next.icbCodeLevel2);
      const nextRiskTiers = normalizeRiskTiers(next.riskTiers);
      const prevParsed = prevRouteRef.current.parsed;
      const routeChanged =
        nextSector !== prevParsed.icbCodeLevel2 ||
        next.exchange !== prevParsed.exchange ||
        next.altmanZone !== prevParsed.altmanZone ||
        next.beneishFlag !== prevParsed.beneishFlag ||
        next.minFScore !== prevParsed.minFScore ||
        nextRiskTiers.join(",") !== prevParsed.riskTiers.join(",");
      if (routeChanged && hasAnyParsedRouteFilter(prevParsed)) {
        if (onClearRouteParams) {
          onClearRouteParams();
        } else {
          onClearSectorParam?.();
        }
      }
      setFilters({
        ...next,
        icbCodeLevel2: nextSector,
        riskTiers: nextRiskTiers,
      });
    },
    [onClearRouteParams, onClearSectorParam],
  );

  const resetFilters = useCallback(() => {
    if (onClearRouteParams) {
      onClearRouteParams();
    } else {
      onClearSectorParam?.();
    }
    setFilters(DEFAULT_SCREENER_FILTERS);
  }, [onClearRouteParams, onClearSectorParam]);

  const clearSector = useCallback(() => {
    onClearSectorParam?.();
    setFilters((curr) => ({ ...curr, icbCodeLevel2: null }));
  }, [onClearSectorParam]);

  const setSort = useCallback((sortBy: ScreenerSortBy, sortDir?: ScreenerSortDir) => {
    setFilters((curr) => {
      if (sortDir) {
        return { ...curr, sortBy, sortDir };
      }
      if (curr.sortBy === sortBy) {
        return { ...curr, sortDir: curr.sortDir === "desc" ? "asc" : "desc" };
      }
      const defaultDir: ScreenerSortDir = sortBy === "ticker" ? "asc" : "desc";
      return { ...curr, sortBy, sortDir: defaultDir };
    });
  }, []);

  return {
    filters,
    setSearchQuery,
    applyFilters,
    resetFilters,
    clearSector,
    setSort,
  };
}
