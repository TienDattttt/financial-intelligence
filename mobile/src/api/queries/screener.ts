import { useCallback, useState } from "react";
import {
  keepPreviousData,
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

export interface ScreenerSortOption {
  readonly key: ScreenerSortBy;
  readonly label: string;
  readonly shortLabel: string;
  readonly group: "risk" | "profit" | "leverage" | "valuation" | "identity";
}

export const SCREENER_SORT_OPTIONS: readonly ScreenerSortOption[] = [
  { key: "calibrated_distress_prob", label: "Xác suất kiệt quệ 1Y", shortLabel: "XS kiệt quệ", group: "risk" },
  { key: "altman_z_double_prime", label: "Altman Z″", shortLabel: "Altman Z″", group: "risk" },
  { key: "piotroski_f_score", label: "Piotroski F-Score", shortLabel: "F-Score", group: "risk" },
  { key: "beneish_m8_score", label: "Beneish M-Score", shortLabel: "M-Score", group: "risk" },
  { key: "red_flag_count", label: "Số cờ đỏ", shortLabel: "Cờ đỏ", group: "risk" },
  { key: "roe_total", label: "ROE tổng (%)", shortLabel: "ROE", group: "profit" },
  { key: "roe_parent", label: "ROE CĐ mẹ (%)", shortLabel: "ROE mẹ", group: "profit" },
  { key: "roa", label: "ROA (%)", shortLabel: "ROA", group: "profit" },
  { key: "eps_ttm_estimated", label: "EPS TTM (đ/cp)", shortLabel: "EPS TTM", group: "profit" },
  { key: "ebit_margin", label: "Biên EBIT (%)", shortLabel: "Biên EBIT", group: "profit" },
  { key: "revenue_growth_yoy", label: "Tăng trưởng DT YoY (%)", shortLabel: "TT DT YoY", group: "profit" },
  { key: "debt_to_equity", label: "Nợ / VCSH (×)", shortLabel: "Nợ/VCSH", group: "leverage" },
  { key: "liabilities_to_assets", label: "Nợ / Tổng tài sản (%)", shortLabel: "Nợ/TS", group: "leverage" },
  { key: "interest_coverage", label: "Khả năng trả lãi (×)", shortLabel: "Trả lãi", group: "leverage" },
  { key: "cfo_ttm", label: "CFO TTM (tỷ VND)", shortLabel: "CFO TTM", group: "leverage" },
  { key: "ocf_to_total_liabilities", label: "OCF / Tổng nợ (×)", shortLabel: "OCF/Nợ", group: "leverage" },
  { key: "pe_ttm", label: "P/E TTM (×)", shortLabel: "P/E", group: "valuation" },
  { key: "pb_ratio", label: "P/B (×)", shortLabel: "P/B", group: "valuation" },
  { key: "market_cap_vnd", label: "Vốn hóa thị trường", shortLabel: "Vốn hóa", group: "valuation" },
  { key: "ticker", label: "Mã chứng khoán (A–Z)", shortLabel: "Mã CK", group: "identity" },
];

export const V3_NUMERIC_ROUTE_PARAM_KEYS = [
  "min_roe_parent",
  "max_roe_parent",
  "min_roa",
  "max_roa",
  "min_revenue_growth_yoy",
  "max_revenue_growth_yoy",
  "min_liabilities_to_assets",
  "max_liabilities_to_assets",
  "min_debt_to_equity",
  "max_debt_to_equity",
  "min_cfo_ttm",
  "max_cfo_ttm",
  "min_pe_ttm",
  "max_pe_ttm",
  "min_pb_ratio",
  "max_pb_ratio",
  "min_market_cap_bn_vnd",
  "max_market_cap_bn_vnd",
] as const;

export type V3NumericRouteParamKey = (typeof V3_NUMERIC_ROUTE_PARAM_KEYS)[number];

export interface ScreenerRouteFilterParams {
  readonly sector?: string | null;
  readonly exchange?: string | null;
  readonly q?: string | null;
  readonly altmanZone?: string | null;
  readonly beneishFlag?: string | null;
  readonly minFScore?: string | number | null;
  readonly riskTiers?: string | readonly string[] | null;
  readonly minRedFlags?: string | number | null;
  readonly maxRedFlags?: string | number | null;
  readonly minDistressProb?: string | number | null;
  readonly maxDistressProb?: string | number | null;
  readonly anomalyFlag?: string | boolean | null;
  readonly clusterId?: string | number | null;
  readonly sortBy?: string | null;
  readonly sortDir?: string | null;
  readonly min_roe_parent?: string | number | null;
  readonly max_roe_parent?: string | number | null;
  readonly min_roa?: string | number | null;
  readonly max_roa?: string | number | null;
  readonly min_revenue_growth_yoy?: string | number | null;
  readonly max_revenue_growth_yoy?: string | number | null;
  readonly min_liabilities_to_assets?: string | number | null;
  readonly max_liabilities_to_assets?: string | number | null;
  readonly min_debt_to_equity?: string | number | null;
  readonly max_debt_to_equity?: string | number | null;
  readonly min_cfo_ttm?: string | number | null;
  readonly max_cfo_ttm?: string | number | null;
  readonly min_pe_ttm?: string | number | null;
  readonly max_pe_ttm?: string | number | null;
  readonly min_pb_ratio?: string | number | null;
  readonly max_pb_ratio?: string | number | null;
  readonly min_market_cap_bn_vnd?: string | number | null;
  readonly max_market_cap_bn_vnd?: string | number | null;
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
  readonly minDistressProbPct: number | null;
  readonly maxDistressProbPct: number | null;
  readonly minRedFlags: number | null;
  readonly maxRedFlags: number | null;
  readonly anomalyFlag: boolean | null;
  readonly clusterId: number | null;
  readonly minRoePct: number | null;
  readonly maxRoePct: number | null;
  readonly minRoaPct: number | null;
  readonly maxRoaPct: number | null;
  readonly minRevenueGrowthYoyPct: number | null;
  readonly maxRevenueGrowthYoyPct: number | null;
  readonly minLiabilitiesToAssetsPct: number | null;
  readonly maxLiabilitiesToAssetsPct: number | null;
  readonly minDebtToEquity: number | null;
  readonly maxDebtToEquity: number | null;
  readonly minCfoTtmBn: number | null;
  readonly maxCfoTtmBn: number | null;
  readonly minPeTtm: number | null;
  readonly maxPeTtm: number | null;
  readonly minPbRatio: number | null;
  readonly maxPbRatio: number | null;
  readonly minMarketCapBnVnd: number | null;
  readonly maxMarketCapBnVnd: number | null;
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
  minDistressProbPct: null,
  maxDistressProbPct: null,
  minRedFlags: null,
  maxRedFlags: null,
  anomalyFlag: null,
  clusterId: null,
  minRoePct: null,
  maxRoePct: null,
  minRoaPct: null,
  maxRoaPct: null,
  minRevenueGrowthYoyPct: null,
  maxRevenueGrowthYoyPct: null,
  minLiabilitiesToAssetsPct: null,
  maxLiabilitiesToAssetsPct: null,
  minDebtToEquity: null,
  maxDebtToEquity: null,
  minCfoTtmBn: null,
  maxCfoTtmBn: null,
  minPeTtm: null,
  maxPeTtm: null,
  minPbRatio: null,
  maxPbRatio: null,
  minMarketCapBnVnd: null,
  maxMarketCapBnVnd: null,
  sortBy: "calibrated_distress_prob",
  sortDir: "desc",
};

const VALID_EXCHANGES = new Set<ScreenerExchange>(["HOSE", "HNX", "UPCOM"]);
const VALID_ALTMAN_ZONES = new Set<ScreenerAltmanZone>(["SAFE_ZONE", "GREY_ZONE", "DISTRESS_ZONE"]);
const VALID_BENEISH_FLAGS = new Set<ScreenerBeneishFlag>([
  "VALID",
  "HIGH_MANIPULATION_RISK_SCREEN",
  "MIXED_TAXONOMY",
  "MISSING_PRIOR_YEAR_BASE",
  "MISSING_DEPRECIATION_DIRECT_CF",
  "MISSING_OR_INVALID_INPUT",
]);
const VALID_SORT_BY = new Set<ScreenerSortBy>(SCREENER_SORT_OPTIONS.map((opt) => opt.key));

type NumericRangeMapping = readonly [
  minStateKey: keyof ScreenerFiltersState,
  maxStateKey: keyof ScreenerFiltersState,
  minApiKey: keyof ScreenerQueryParams,
  maxApiKey: keyof ScreenerQueryParams,
  scaleToApi: number,
];

const NUMERIC_RANGE_MAPPINGS: readonly NumericRangeMapping[] = [
  ["minRoePct", "maxRoePct", "min_roe_parent", "max_roe_parent", 0.01],
  ["minRoaPct", "maxRoaPct", "min_roa", "max_roa", 0.01],
  ["minRevenueGrowthYoyPct", "maxRevenueGrowthYoyPct", "min_revenue_growth_yoy", "max_revenue_growth_yoy", 0.01],
  ["minLiabilitiesToAssetsPct", "maxLiabilitiesToAssetsPct", "min_liabilities_to_assets", "max_liabilities_to_assets", 0.01],
  ["minDebtToEquity", "maxDebtToEquity", "min_debt_to_equity", "max_debt_to_equity", 1],
  ["minCfoTtmBn", "maxCfoTtmBn", "min_cfo_ttm", "max_cfo_ttm", 1_000_000_000],
  ["minPeTtm", "maxPeTtm", "min_pe_ttm", "max_pe_ttm", 1],
  ["minPbRatio", "maxPbRatio", "min_pb_ratio", "max_pb_ratio", 1],
  ["minMarketCapBnVnd", "maxMarketCapBnVnd", "min_market_cap_bn_vnd", "max_market_cap_bn_vnd", 1],
];

function normalizeSectorCode(raw: string | null | undefined): string | null {
  if (typeof raw !== "string") return null;
  const cleaned = raw.trim();
  return cleaned.length > 0 ? cleaned : null;
}

function normalizeRiskTiers(tiers: readonly ScreenerRiskTier[]): ScreenerRiskTier[] {
  const unique = new Set<ScreenerRiskTier>();
  for (const tier of tiers) {
    if (tier === "R1" || tier === "R2" || tier === "R3" || tier === "R4" || tier === "R5") {
      unique.add(tier);
    }
  }
  return Array.from(unique).sort();
}

function parseEnum<T extends string>(raw: string | null | undefined, valid: Set<T>): T | null {
  if (typeof raw !== "string") return null;
  const upper = raw.trim().toUpperCase() as T;
  return valid.has(upper) ? upper : null;
}

function parseBoundedInt(raw: string | number | null | undefined, min: number, max: number): number | null {
  const n = typeof raw === "number" ? raw : typeof raw === "string" && raw.trim() ? Number(raw.trim()) : NaN;
  return Number.isFinite(n) ? Math.min(max, Math.max(min, Math.trunc(n))) : null;
}

function parseOptionalNumber(raw: unknown): number | null {
  if (typeof raw === "number") return Number.isFinite(raw) ? raw : null;
  if (typeof raw === "string") {
    const cleaned = raw.trim().replace(",", ".");
    if (!cleaned) return null;
    const parsed = Number(cleaned);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function parseRouteProbPct(raw: string | number | null | undefined): number | null {
  const num = parseOptionalNumber(raw);
  if (num === null) return null;
  const pct = num > 0 && num <= 1 ? num * 100 : num;
  return Math.min(100, Math.max(0, Number(pct.toFixed(2))));
}

function parseRouteBoolean(raw: string | boolean | null | undefined): boolean | null {
  if (typeof raw === "boolean") return raw;
  if (typeof raw !== "string") return null;
  const lower = raw.trim().toLowerCase();
  return lower === "true" || lower === "1" ? true : lower === "false" || lower === "0" ? false : null;
}

function parseRouteRiskTiers(raw: string | readonly string[] | null | undefined): ScreenerRiskTier[] {
  if (!raw) return [];
  const rawTokens = Array.isArray(raw) ? raw : String(raw).split(",");
  return normalizeRiskTiers(
    rawTokens
      .map((item) => (typeof item === "string" ? item.trim().toUpperCase() : ""))
      .filter(Boolean) as ScreenerRiskTier[],
  );
}

export interface ParsedRouteFilters {
  readonly icbCodeLevel2: string | null;
  readonly exchange: ScreenerExchange | null;
  readonly q: string;
  readonly altmanZone: ScreenerAltmanZone | null;
  readonly beneishFlag: ScreenerBeneishFlag | null;
  readonly minFScore: number | null;
  readonly riskTiers: readonly ScreenerRiskTier[];
  readonly minRedFlags: number | null;
  readonly maxRedFlags: number | null;
  readonly minDistressProbPct: number | null;
  readonly maxDistressProbPct: number | null;
  readonly anomalyFlag: boolean | null;
  readonly clusterId: number | null;
  readonly minRoePct: number | null;
  readonly maxRoePct: number | null;
  readonly minRoaPct: number | null;
  readonly maxRoaPct: number | null;
  readonly minRevenueGrowthYoyPct: number | null;
  readonly maxRevenueGrowthYoyPct: number | null;
  readonly minLiabilitiesToAssetsPct: number | null;
  readonly maxLiabilitiesToAssetsPct: number | null;
  readonly minDebtToEquity: number | null;
  readonly maxDebtToEquity: number | null;
  readonly minCfoTtmBn: number | null;
  readonly maxCfoTtmBn: number | null;
  readonly minPeTtm: number | null;
  readonly maxPeTtm: number | null;
  readonly minPbRatio: number | null;
  readonly maxPbRatio: number | null;
  readonly minMarketCapBnVnd: number | null;
  readonly maxMarketCapBnVnd: number | null;
  readonly sortBy: ScreenerSortBy | null;
  readonly sortDir: ScreenerSortDir | null;
}

const EMPTY_PARSED_ROUTE: ParsedRouteFilters = {
  icbCodeLevel2: null,
  exchange: null,
  q: "",
  altmanZone: null,
  beneishFlag: null,
  minFScore: null,
  riskTiers: [],
  minRedFlags: null,
  maxRedFlags: null,
  minDistressProbPct: null,
  maxDistressProbPct: null,
  anomalyFlag: null,
  clusterId: null,
  minRoePct: null,
  maxRoePct: null,
  minRoaPct: null,
  maxRoaPct: null,
  minRevenueGrowthYoyPct: null,
  maxRevenueGrowthYoyPct: null,
  minLiabilitiesToAssetsPct: null,
  maxLiabilitiesToAssetsPct: null,
  minDebtToEquity: null,
  maxDebtToEquity: null,
  minCfoTtmBn: null,
  maxCfoTtmBn: null,
  minPeTtm: null,
  maxPeTtm: null,
  minPbRatio: null,
  maxPbRatio: null,
  minMarketCapBnVnd: null,
  maxMarketCapBnVnd: null,
  sortBy: null,
  sortDir: null,
};

function scaleUiToApiValue(value: number, scale: number): number {
  return scale < 1 ? Number((value * scale).toFixed(6)) : value * scale;
}

function scaleApiToUiValue(raw: unknown, scale: number): number | null {
  const num = parseOptionalNumber(raw);
  if (num === null) return null;
  return Number((num / scale).toFixed(4));
}

export function parseScreenerRouteFilters(
  input?: string | null | ScreenerRouteFilterParams,
): ParsedRouteFilters {
  if (typeof input === "string" || input === null || input === undefined) {
    return { ...EMPTY_PARSED_ROUTE, icbCodeLevel2: normalizeSectorCode(input) };
  }
  const rawSortBy = typeof input.sortBy === "string" ? input.sortBy.trim() : "";
  const rawSortDir = typeof input.sortDir === "string" ? input.sortDir.trim().toLowerCase() : "";
  const record = input as Record<string, unknown>;
  const numericState: Record<string, number | null> = {};
  for (const [minK, maxK, minApi, maxApi, scale] of NUMERIC_RANGE_MAPPINGS) {
    numericState[minK] = scaleApiToUiValue(record[minApi], scale);
    numericState[maxK] = scaleApiToUiValue(record[maxApi], scale);
  }
  return {
    ...EMPTY_PARSED_ROUTE,
    ...numericState,
    icbCodeLevel2: normalizeSectorCode(input.sector),
    exchange: parseEnum(input.exchange, VALID_EXCHANGES),
    q: typeof input.q === "string" ? input.q.trim().slice(0, SCREENER_SEARCH_MAX_LENGTH) : "",
    altmanZone: parseEnum(input.altmanZone, VALID_ALTMAN_ZONES),
    beneishFlag: parseEnum(input.beneishFlag, VALID_BENEISH_FLAGS),
    minFScore: parseBoundedInt(input.minFScore, 0, 9),
    riskTiers: parseRouteRiskTiers(input.riskTiers),
    minRedFlags: parseBoundedInt(input.minRedFlags, 0, 10),
    maxRedFlags: parseBoundedInt(input.maxRedFlags, 0, 10),
    minDistressProbPct: parseRouteProbPct(input.minDistressProb),
    maxDistressProbPct: parseRouteProbPct(input.maxDistressProb),
    anomalyFlag: parseRouteBoolean(input.anomalyFlag),
    clusterId: parseBoundedInt(input.clusterId, 0, 12),
    sortBy: VALID_SORT_BY.has(rawSortBy as ScreenerSortBy) ? (rawSortBy as ScreenerSortBy) : null,
    sortDir: rawSortDir === "asc" || rawSortDir === "desc" ? rawSortDir : null,
  };
}

function hasAnyParsedRouteFilter(p: ParsedRouteFilters): boolean {
  if (
    p.icbCodeLevel2 || p.exchange || p.q || p.altmanZone || p.beneishFlag ||
    p.minFScore !== null || p.riskTiers.length > 0 || p.minRedFlags !== null ||
    p.maxRedFlags !== null || p.minDistressProbPct !== null || p.maxDistressProbPct !== null ||
    p.anomalyFlag !== null || p.clusterId !== null || p.sortBy !== null || p.sortDir !== null
  ) {
    return true;
  }
  for (const [minK, maxK] of NUMERIC_RANGE_MAPPINGS) {
    if (
      p[minK as keyof ParsedRouteFilters] !== null ||
      p[maxK as keyof ParsedRouteFilters] !== null
    ) {
      return true;
    }
  }
  return false;
}

export function createInitialScreenerFilters(
  initialSectorOrParams?: string | null | ScreenerRouteFilterParams,
): ScreenerFiltersState {
  const p = parseScreenerRouteFilters(initialSectorOrParams);
  return {
    ...DEFAULT_SCREENER_FILTERS,
    icbCodeLevel2: p.icbCodeLevel2,
    exchange: p.exchange,
    q: p.q,
    altmanZone: p.altmanZone,
    beneishFlag: p.beneishFlag,
    minFScore: p.minFScore,
    riskTiers: [...p.riskTiers],
    minRedFlags: p.minRedFlags,
    maxRedFlags: p.maxRedFlags,
    minDistressProbPct: p.minDistressProbPct,
    maxDistressProbPct: p.maxDistressProbPct,
    anomalyFlag: p.anomalyFlag,
    clusterId: p.clusterId,
    minRoePct: p.minRoePct,
    maxRoePct: p.maxRoePct,
    minRoaPct: p.minRoaPct,
    maxRoaPct: p.maxRoaPct,
    minRevenueGrowthYoyPct: p.minRevenueGrowthYoyPct,
    maxRevenueGrowthYoyPct: p.maxRevenueGrowthYoyPct,
    minLiabilitiesToAssetsPct: p.minLiabilitiesToAssetsPct,
    maxLiabilitiesToAssetsPct: p.maxLiabilitiesToAssetsPct,
    minDebtToEquity: p.minDebtToEquity,
    maxDebtToEquity: p.maxDebtToEquity,
    minCfoTtmBn: p.minCfoTtmBn,
    maxCfoTtmBn: p.maxCfoTtmBn,
    minPeTtm: p.minPeTtm,
    maxPeTtm: p.maxPeTtm,
    minPbRatio: p.minPbRatio,
    maxPbRatio: p.maxPbRatio,
    minMarketCapBnVnd: p.minMarketCapBnVnd,
    maxMarketCapBnVnd: p.maxMarketCapBnVnd,
    sortBy: p.sortBy ?? DEFAULT_SCREENER_FILTERS.sortBy,
    sortDir: p.sortDir ?? DEFAULT_SCREENER_FILTERS.sortDir,
  };
}

export function countActiveScreenerFilters(f: ScreenerFiltersState): number {
  let count = 0;
  if (normalizeSectorCode(f.icbCodeLevel2)) count += 1;
  if (f.exchange) count += 1;
  if (f.riskTiers.length > 0) count += 1;
  if (f.altmanZone) count += 1;
  if (f.beneishFlag) count += 1;
  if (f.minFScore !== null && Number.isFinite(f.minFScore)) count += 1;
  if (f.minDistressProbPct !== null || f.maxDistressProbPct !== null) count += 1;
  if (f.minRedFlags !== null || f.maxRedFlags !== null) count += 1;
  if (f.anomalyFlag !== null) count += 1;
  if (f.clusterId !== null && Number.isFinite(f.clusterId)) count += 1;
  for (const [minK, maxK] of NUMERIC_RANGE_MAPPINGS) {
    if (f[minK] !== null || f[maxK] !== null) count += 1;
  }
  return count;
}

export function serializeScreenerFiltersToSavedJson(
  f: ScreenerFiltersState,
): Record<string, unknown> {
  const out: Record<string, unknown> = { sort_by: f.sortBy, sort_dir: f.sortDir };
  if (f.q.trim()) out.q = f.q.trim();
  if (f.icbCodeLevel2) out.icb_code_level2 = f.icbCodeLevel2;
  if (f.exchange) out.exchange = f.exchange;
  if (f.riskTiers.length > 0) out.risk_tiers = [...f.riskTiers];
  if (f.altmanZone) out.altman_zone = f.altmanZone;
  if (f.beneishFlag) out.beneish_flag = f.beneishFlag;
  if (f.minFScore !== null) out.min_f_score = f.minFScore;
  if (f.minDistressProbPct !== null) out.min_distress_prob = f.minDistressProbPct / 100;
  if (f.maxDistressProbPct !== null) out.max_distress_prob = f.maxDistressProbPct / 100;
  if (f.minRedFlags !== null) out.min_red_flags = f.minRedFlags;
  if (f.maxRedFlags !== null) out.max_red_flags = f.maxRedFlags;
  if (f.anomalyFlag !== null) out.anomaly_flag = f.anomalyFlag;
  if (f.clusterId !== null) out.cluster_id = f.clusterId;
  for (const [minK, maxK, minApi, maxApi, scale] of NUMERIC_RANGE_MAPPINGS) {
    const minV = f[minK];
    const maxV = f[maxK];
    if (typeof minV === "number" && Number.isFinite(minV)) out[minApi] = scaleUiToApiValue(minV, scale);
    if (typeof maxV === "number" && Number.isFinite(maxV)) out[maxApi] = scaleUiToApiValue(maxV, scale);
  }
  return out;
}

export function hydrateScreenerFiltersFromSavedJson(
  raw: Record<string, unknown> | null | undefined,
): ScreenerFiltersState {
  if (!raw || typeof raw !== "object") return { ...DEFAULT_SCREENER_FILTERS };
  const readStr = (keys: readonly string[]): string | null => {
    for (const k of keys) {
      const v = raw[k];
      if (typeof v === "string" && v.trim()) return v.trim();
    }
    return null;
  };
  const sortByRaw = readStr(["sort_by", "sortBy"]);
  const sortDirRaw = readStr(["sort_dir", "sortDir"]);
  const rawTiers = raw.risk_tiers ?? raw.riskTiers ?? raw.risk_tier ?? raw.riskTier;

  const base: Record<string, unknown> = {
    ...DEFAULT_SCREENER_FILTERS,
    q: readStr(["q"]) ?? "",
    icbCodeLevel2: normalizeSectorCode(readStr(["icb_code_level2", "sector", "icbCodeLevel2"])),
    exchange: parseEnum(readStr(["exchange"]), VALID_EXCHANGES),
    riskTiers: parseRouteRiskTiers(
      Array.isArray(rawTiers) || typeof rawTiers === "string"
        ? (rawTiers as string | readonly string[])
        : null,
    ),
    altmanZone: parseEnum(readStr(["altman_zone", "altmanZone"]), VALID_ALTMAN_ZONES),
    beneishFlag: parseEnum(readStr(["beneish_flag", "beneishFlag"]), VALID_BENEISH_FLAGS),
    minFScore: parseBoundedInt((raw.min_f_score ?? raw.minFScore) as string | number | null, 0, 9),
    minDistressProbPct: parseRouteProbPct(raw.min_distress_prob as string | number | null),
    maxDistressProbPct: parseRouteProbPct(raw.max_distress_prob as string | number | null),
    minRedFlags: parseBoundedInt(raw.min_red_flags as string | number | null, 0, 10),
    maxRedFlags: parseBoundedInt(raw.max_red_flags as string | number | null, 0, 10),
    anomalyFlag: parseRouteBoolean(raw.anomaly_flag as string | boolean | null),
    clusterId: parseBoundedInt(raw.cluster_id as string | number | null, 0, 12),
    sortBy:
      sortByRaw && VALID_SORT_BY.has(sortByRaw as ScreenerSortBy)
        ? (sortByRaw as ScreenerSortBy)
        : DEFAULT_SCREENER_FILTERS.sortBy,
    sortDir:
      sortDirRaw === "asc" || sortDirRaw === "desc" ? sortDirRaw : DEFAULT_SCREENER_FILTERS.sortDir,
  };

  for (const [minK, maxK, minApi, maxApi, scale] of NUMERIC_RANGE_MAPPINGS) {
    const minVal = parseOptionalNumber(raw[minApi]);
    const maxVal = parseOptionalNumber(raw[maxApi]);
    if (minVal !== null) base[minK] = Number((minVal / scale).toFixed(2));
    if (maxVal !== null) base[maxK] = Number((maxVal / scale).toFixed(2));
  }
  return base as unknown as ScreenerFiltersState;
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
  if (cleanedDate) params.period_end_date = cleanedDate;
  const cleanedQ = filters.q.trim().slice(0, SCREENER_SEARCH_MAX_LENGTH);
  if (cleanedQ) params.q = cleanedQ;
  const cleanedSector = normalizeSectorCode(filters.icbCodeLevel2);
  if (cleanedSector) params.icb_code_level2 = cleanedSector;
  if (filters.exchange) params.exchange = filters.exchange;
  const sortedTiers = normalizeRiskTiers(filters.riskTiers);
  if (sortedTiers.length > 0) params.risk_tiers = sortedTiers.join(",");
  if (filters.altmanZone) params.altman_zone = filters.altmanZone;
  if (filters.beneishFlag) params.beneish_flag = filters.beneishFlag;
  if (filters.minFScore !== null && Number.isFinite(filters.minFScore)) {
    params.min_f_score = Math.min(9, Math.max(0, Math.trunc(filters.minFScore)));
  }
  if (filters.minDistressProbPct !== null && Number.isFinite(filters.minDistressProbPct)) {
    params.min_distress_prob = Math.min(1, Math.max(0, filters.minDistressProbPct / 100));
  }
  if (filters.maxDistressProbPct !== null && Number.isFinite(filters.maxDistressProbPct)) {
    params.max_distress_prob = Math.min(1, Math.max(0, filters.maxDistressProbPct / 100));
  }
  if (filters.minRedFlags !== null && Number.isFinite(filters.minRedFlags)) {
    params.min_red_flags = Math.min(10, Math.max(0, Math.trunc(filters.minRedFlags)));
  }
  if (filters.maxRedFlags !== null && Number.isFinite(filters.maxRedFlags)) {
    params.max_red_flags = Math.min(10, Math.max(0, Math.trunc(filters.maxRedFlags)));
  }
  if (filters.anomalyFlag !== null) params.anomaly_flag = filters.anomalyFlag;
  if (filters.clusterId !== null && Number.isFinite(filters.clusterId)) {
    params.cluster_id = Math.max(0, Math.trunc(filters.clusterId));
  }

  const mutableParams = params as Record<string, unknown>;
  for (const [minK, maxK, minApi, maxApi, scale] of NUMERIC_RANGE_MAPPINGS) {
    const minVal = filters[minK];
    const maxVal = filters[maxK];
    if (typeof minVal === "number" && Number.isFinite(minVal)) mutableParams[minApi] = scaleUiToApiValue(minVal, scale);
    if (typeof maxVal === "number" && Number.isFinite(maxVal)) mutableParams[maxApi] = scaleUiToApiValue(maxVal, scale);
  }
  return params;
}

export function buildScreenerPath(params: ScreenerQueryParams): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params).sort(([a], [b]) => a.localeCompare(b))) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  return `/api/v1/screener?${search.toString()}`;
}

function buildScreenerExportQueryString(params: ScreenerQueryParams): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params).sort(([a], [b]) => a.localeCompare(b))) {
    if (key === "limit" || key === "offset") continue;
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  return search.toString();
}

export function buildScreenerCsvExportPath(params: ScreenerQueryParams): string {
  const qs = buildScreenerExportQueryString(params);
  return qs ? `/api/v1/screener/export?${qs}` : "/api/v1/screener/export";
}

export function buildScreenerXlsxExportPath(params: ScreenerQueryParams): string {
  const qs = buildScreenerExportQueryString(params);
  return qs ? `/api/v3/exports/screener.xlsx?${qs}` : "/api/v3/exports/screener.xlsx";
}

export function buildScreenerQueryKey(
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate: string | null | undefined,
  filters: ScreenerFiltersState,
) {
  return [
    "screener",
    scope,
    periodType,
    periodEndDate ?? "latest",
    {
      ...filters,
      q: filters.q.trim().slice(0, SCREENER_SEARCH_MAX_LENGTH).toUpperCase(),
      icbCodeLevel2: normalizeSectorCode(filters.icbCodeLevel2),
      riskTiers: normalizeRiskTiers(filters.riskTiers).join(","),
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
        buildScreenerQueryParams({ scope, periodType, periodEndDate, filters, offset: pageParam, limit: SCREENER_PAGE_LIMIT }),
        signal,
      ),
    getNextPageParam: (lastPage) => {
      const nextOffset = lastPage.offset + lastPage.items.length;
      return lastPage.items.length === 0 || nextOffset >= lastPage.total ? undefined : nextOffset;
    },
    placeholderData: keepPreviousData,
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
  const routeSignature = JSON.stringify(parsedRoute);
  const [filters, setFilters] = useState<ScreenerFiltersState>(() =>
    createInitialScreenerFilters(initialSectorOrParams),
  );
  const [prevRouteState, setPrevRouteState] = useState<{
    signature: string;
    parsed: ParsedRouteFilters;
  }>({
    signature: routeSignature,
    parsed: parsedRoute,
  });

  if (routeSignature !== prevRouteState.signature) {
    const prev = prevRouteState.parsed;
    setPrevRouteState({ signature: routeSignature, parsed: parsedRoute });

    if (hasAnyParsedRouteFilter(parsedRoute)) {
      setFilters(createInitialScreenerFilters(initialSectorOrParams));
    } else {
      setFilters((curr) => {
        const nextNumeric: Record<string, unknown> = {};
        for (const [minK, maxK] of NUMERIC_RANGE_MAPPINGS) {
          const prevMin = prev[minK as keyof ParsedRouteFilters];
          const prevMax = prev[maxK as keyof ParsedRouteFilters];
          nextNumeric[minK] = prevMin !== null && curr[minK] === prevMin ? null : curr[minK];
          nextNumeric[maxK] = prevMax !== null && curr[maxK] === prevMax ? null : curr[maxK];
        }
        return {
          ...curr,
          ...nextNumeric,
          icbCodeLevel2: prev.icbCodeLevel2 && curr.icbCodeLevel2 === prev.icbCodeLevel2 ? null : curr.icbCodeLevel2,
          exchange: prev.exchange && curr.exchange === prev.exchange ? null : curr.exchange,
          q: prev.q && curr.q === prev.q ? "" : curr.q,
          altmanZone: prev.altmanZone && curr.altmanZone === prev.altmanZone ? null : curr.altmanZone,
          beneishFlag: prev.beneishFlag && curr.beneishFlag === prev.beneishFlag ? null : curr.beneishFlag,
          minFScore: prev.minFScore !== null && curr.minFScore === prev.minFScore ? null : curr.minFScore,
          riskTiers: prev.riskTiers.length > 0 && curr.riskTiers.join(",") === prev.riskTiers.join(",") ? [] : curr.riskTiers,
          minRedFlags: prev.minRedFlags !== null && curr.minRedFlags === prev.minRedFlags ? null : curr.minRedFlags,
          maxRedFlags: prev.maxRedFlags !== null && curr.maxRedFlags === prev.maxRedFlags ? null : curr.maxRedFlags,
          minDistressProbPct: prev.minDistressProbPct !== null && curr.minDistressProbPct === prev.minDistressProbPct ? null : curr.minDistressProbPct,
          maxDistressProbPct: prev.maxDistressProbPct !== null && curr.maxDistressProbPct === prev.maxDistressProbPct ? null : curr.maxDistressProbPct,
          anomalyFlag: prev.anomalyFlag !== null && curr.anomalyFlag === prev.anomalyFlag ? null : curr.anomalyFlag,
          clusterId: prev.clusterId !== null && curr.clusterId === prev.clusterId ? null : curr.clusterId,
        };
      });
    }
  }

  const setSearchQuery = useCallback((q: string) => {
    const clamped = q.slice(0, SCREENER_SEARCH_MAX_LENGTH);
    setFilters((curr) => (curr.q === clamped ? curr : { ...curr, q: clamped }));
  }, [setFilters]);

  const applyFilters = useCallback(
    (next: ScreenerFiltersState) => {
      const nextSector = normalizeSectorCode(next.icbCodeLevel2);
      const nextRiskTiers = normalizeRiskTiers(next.riskTiers);
      const prev = prevRouteState.parsed;
      const numericChanged = NUMERIC_RANGE_MAPPINGS.some(
        ([minK, maxK]) =>
          next[minK] !== prev[minK as keyof ParsedRouteFilters] ||
          next[maxK] !== prev[maxK as keyof ParsedRouteFilters],
      );
      const routeChanged =
        numericChanged ||
        nextSector !== prev.icbCodeLevel2 ||
        next.exchange !== prev.exchange ||
        next.altmanZone !== prev.altmanZone ||
        next.beneishFlag !== prev.beneishFlag ||
        next.minFScore !== prev.minFScore ||
        next.minRedFlags !== prev.minRedFlags ||
        next.maxRedFlags !== prev.maxRedFlags ||
        next.minDistressProbPct !== prev.minDistressProbPct ||
        next.maxDistressProbPct !== prev.maxDistressProbPct ||
        next.anomalyFlag !== prev.anomalyFlag ||
        next.clusterId !== prev.clusterId ||
        nextRiskTiers.join(",") !== prev.riskTiers.join(",");
      if (routeChanged && hasAnyParsedRouteFilter(prev)) {
        if (onClearRouteParams) onClearRouteParams();
        else onClearSectorParam?.();
      }
      setFilters({ ...next, icbCodeLevel2: nextSector, riskTiers: nextRiskTiers });
    },
    [onClearRouteParams, onClearSectorParam, prevRouteState.parsed, setFilters],
  );

  const resetFilters = useCallback(() => {
    if (onClearRouteParams) onClearRouteParams();
    else onClearSectorParam?.();
    setFilters(DEFAULT_SCREENER_FILTERS);
  }, [onClearRouteParams, onClearSectorParam, setFilters]);

  const clearSector = useCallback(() => {
    onClearSectorParam?.();
    setFilters((curr) => ({ ...curr, icbCodeLevel2: null }));
  }, [onClearSectorParam, setFilters]);

  const setSort = useCallback((sortBy: ScreenerSortBy, sortDir?: ScreenerSortDir) => {
    setFilters((curr) => {
      if (sortDir) return { ...curr, sortBy, sortDir };
      if (curr.sortBy === sortBy) return { ...curr, sortDir: curr.sortDir === "desc" ? "asc" : "desc" };
      return { ...curr, sortBy, sortDir: sortBy === "ticker" ? "asc" : "desc" };
    });
  }, [setFilters]);

  return { filters, setSearchQuery, applyFilters, resetFilters, clearSector, setSort };
}
