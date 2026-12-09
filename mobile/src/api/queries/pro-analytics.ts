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
import { buildCsvContent } from "@/utils/export-file-io-shared";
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

export type StressSimulationScope = "MARKET" | "COMPANY" | "WATCHLIST";

export interface StressUiShocks {
  readonly revenuePct: number;
  readonly grossMarginPp: number;
  readonly interestRateBps: number;
  readonly fxDepreciationPct: number;
  readonly dsoShockDays?: number;
  readonly dioShockDays?: number;
}

export interface ResolvedStressUiShocks {
  readonly revenuePct: number;
  readonly grossMarginPp: number;
  readonly interestRateBps: number;
  readonly fxDepreciationPct: number;
  readonly dsoShockDays: number;
  readonly dioShockDays: number;
}

export const DEFAULT_STRESS_SHOCKS: ResolvedStressUiShocks = {
  revenuePct: 0,
  grossMarginPp: 0,
  interestRateBps: 0,
  fxDepreciationPct: 0,
  dsoShockDays: 0,
  dioShockDays: 0,
};

export interface StressShockControlBounds {
  readonly uiMin: number;
  readonly uiMax: number;
  readonly step: number;
  readonly unit: string;
  readonly decimalMin: number;
  readonly decimalMax: number;
}

export const STRESS_SHOCK_BOUNDS: Record<
  keyof ResolvedStressUiShocks,
  StressShockControlBounds
> = {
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
  dsoShockDays: {
    uiMin: -90,
    uiMax: 180,
    step: 15,
    unit: "ngày",
    decimalMin: -90,
    decimalMax: 180,
  },
  dioShockDays: {
    uiMin: -90,
    uiMax: 180,
    step: 15,
    unit: "ngày",
    decimalMin: -90,
    decimalMax: 180,
  },
};

export interface StressPresetDef {
  readonly id: string;
  readonly label: string;
  readonly scenarioName: string;
  readonly shocks: ResolvedStressUiShocks;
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
      dsoShockDays: 0,
      dioShockDays: 0,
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
      dsoShockDays: 0,
      dioShockDays: 0,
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
      dsoShockDays: 0,
      dioShockDays: 0,
    },
  },
  {
    id: "double-crisis",
    label: "Khủng hoảng kép",
    scenarioName: "Khủng hoảng kép",
    shocks: {
      revenuePct: -30,
      grossMarginPp: -5,
      interestRateBps: 400,
      fxDepreciationPct: 0,
      dsoShockDays: 30,
      dioShockDays: 15,
    },
  },
];

export function isExtremeStressScenario(shocks: StressUiShocks): boolean {
  return (
    shocks.revenuePct <= -40 ||
    shocks.interestRateBps >= 600 ||
    (shocks.dsoShockDays ?? 0) >= 90
  );
}

export interface ParsedStressRouteInit {
  readonly hasRouteParams: boolean;
  readonly scope: StressSimulationScope;
  readonly companyTicker: string | null;
  readonly watchlistTickers: readonly string[];
  readonly shocks: ResolvedStressUiShocks;
  readonly scenarioName: string;
}

const STRESS_ROUTE_PARAM_KEYS = [
  "scope",
  "tickers",
  "ticker",
  "rev",
  "gm",
  "rate",
  "dso",
  "dio",
  "fx",
  "name",
] as const;

function readSingleStressParam(value: string | string[] | undefined): string | null {
  const raw = Array.isArray(value) ? value[0] : value;
  return typeof raw === "string" && raw.trim().length > 0 ? raw.trim() : null;
}

function parseOptionalShockNumber(raw: string | null): number {
  if (!raw) return 0;
  const parsed = Number(raw.replace(",", "."));
  return Number.isFinite(parsed) ? parsed : 0;
}

function normalizeStressRouteTickers(raw: string | null, maxCount = 50): string[] {
  if (!raw) return [];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const token of raw.split(/[\s,;]+/)) {
    const normalized = normalizeCompanyTicker(token);
    if (!normalized || !isValidCompanyTicker(normalized) || seen.has(normalized)) {
      continue;
    }
    seen.add(normalized);
    out.push(normalized);
    if (out.length >= maxCount) break;
  }
  return out;
}

export function parseStressRouteParams(
  params: Record<string, string | string[] | undefined> | null | undefined,
): ParsedStressRouteInit {
  if (!params) {
    return {
      hasRouteParams: false,
      scope: "MARKET",
      companyTicker: null,
      watchlistTickers: [],
      shocks: DEFAULT_STRESS_SHOCKS,
      scenarioName: "Kịch bản tùy chỉnh",
    };
  }
  const hasRouteParams = STRESS_ROUTE_PARAM_KEYS.some(
    (key) => readSingleStressParam(params[key]) !== null,
  );
  if (!hasRouteParams) {
    return {
      hasRouteParams: false,
      scope: "MARKET",
      companyTicker: null,
      watchlistTickers: [],
      shocks: DEFAULT_STRESS_SHOCKS,
      scenarioName: "Kịch bản tùy chỉnh",
    };
  }

  const rawScope = readSingleStressParam(params.scope)?.toUpperCase();
  const scope: StressSimulationScope =
    rawScope === "COMPANY" || rawScope === "WATCHLIST" ? rawScope : "MARKET";

  const tickersRaw =
    readSingleStressParam(params.tickers) ?? readSingleStressParam(params.ticker);
  const parsedTickers = normalizeStressRouteTickers(tickersRaw, 50);

  const shocks = clampStressUiShocks({
    revenuePct: parseOptionalShockNumber(readSingleStressParam(params.rev)),
    grossMarginPp: parseOptionalShockNumber(readSingleStressParam(params.gm)),
    interestRateBps: parseOptionalShockNumber(readSingleStressParam(params.rate)),
    dsoShockDays: parseOptionalShockNumber(readSingleStressParam(params.dso)),
    dioShockDays: parseOptionalShockNumber(readSingleStressParam(params.dio)),
    fxDepreciationPct: parseOptionalShockNumber(readSingleStressParam(params.fx)),
  });

  const rawName = readSingleStressParam(params.name)?.slice(0, 120) ?? "";
  const matchedPreset = STRESS_PRESETS.find(
    (p) =>
      p.shocks.revenuePct === shocks.revenuePct &&
      p.shocks.grossMarginPp === shocks.grossMarginPp &&
      p.shocks.interestRateBps === shocks.interestRateBps &&
      p.shocks.dsoShockDays === shocks.dsoShockDays &&
      p.shocks.dioShockDays === shocks.dioShockDays &&
      p.shocks.fxDepreciationPct === shocks.fxDepreciationPct,
  );
  const scenarioName =
    rawName || matchedPreset?.scenarioName || "Kịch bản tùy chỉnh";

  return {
    hasRouteParams: true,
    scope,
    companyTicker: scope === "COMPANY" ? (parsedTickers[0] ?? null) : null,
    watchlistTickers: scope === "WATCHLIST" ? parsedTickers : [],
    shocks,
    scenarioName,
  };
}

export function buildStressShareUrl(
  baseWebUrl: string,
  state: {
    readonly scope: StressSimulationScope;
    readonly companyTicker: string | null;
    readonly watchlistTickers: readonly string[];
    readonly shocks: ResolvedStressUiShocks;
    readonly scenarioName: string;
  },
): string {
  let origin = "https://app.finintel.vn";
  const trimmedBase = baseWebUrl.trim();
  if (trimmedBase) {
    try {
      const candidate = /^https?:\/\//i.test(trimmedBase)
        ? trimmedBase
        : `https://${trimmedBase}`;
      origin = new URL(candidate).origin;
    } catch {
      origin = "https://app.finintel.vn";
    }
  }

  const clamped = clampStressUiShocks(state.shocks);
  const search = new URLSearchParams();
  search.set("scope", state.scope);

  if (state.scope === "COMPANY") {
    const cleanTicker = normalizeCompanyTicker(state.companyTicker ?? "");
    if (cleanTicker && isValidCompanyTicker(cleanTicker)) {
      search.set("tickers", cleanTicker);
    }
  } else if (state.scope === "WATCHLIST") {
    const cleanList = sanitizeStressTickers(state.watchlistTickers);
    if (cleanList && cleanList.length > 0) {
      search.set("tickers", cleanList.join(","));
    }
  }

  search.set("rev", String(clamped.revenuePct));
  search.set("gm", String(clamped.grossMarginPp));
  search.set("rate", String(clamped.interestRateBps));
  search.set("dso", String(clamped.dsoShockDays));
  search.set("dio", String(clamped.dioShockDays));
  search.set("fx", String(clamped.fxDepreciationPct));

  const safeName = state.scenarioName.trim().slice(0, 60);
  if (safeName) {
    search.set("name", safeName);
  }

  return `${origin}/stress-test?${search.toString()}`;
}

const STRESS_ISSUERS_CSV_HEADERS = [
  "Mã",
  "Doanh nghiệp",
  "Ngành",
  "Tổng nợ vay (tỷ)",
  "ICR cơ sở (x)",
  "ICR sau sốc (x)",
  "EBIT TTM (tỷ)",
  "EBIT sau sốc (tỷ)",
  "CFO TTM (tỷ)",
  "CFO sau sốc (tỷ)",
] as const;

function formatOptionalBillionCsv(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value)
    ? (value / 1e9).toFixed(1)
    : "";
}

export function buildStressIssuersCsv(items: readonly StressIssuerItem[]): string {
  const rows = items.map((it) => [
    it.ticker,
    it.company_name_vn ?? "",
    it.icb_name_level2 ?? "",
    formatOptionalBillionCsv(it.total_debt),
    it.interest_coverage ?? "",
    it.stressed_interest_coverage ?? "",
    formatOptionalBillionCsv(it.ebit_ttm),
    formatOptionalBillionCsv(it.stressed_ebit_ttm),
    formatOptionalBillionCsv(it.cfo_ttm),
    formatOptionalBillionCsv(it.stressed_cfo_ttm),
  ]);
  return buildCsvContent(STRESS_ISSUERS_CSV_HEADERS, rows);
}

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

export function clampStressUiShocks(shocks: StressUiShocks): ResolvedStressUiShocks {
  const safeDso = shocks.dsoShockDays ?? 0;
  const safeDio = shocks.dioShockDays ?? 0;
  const normalizeNegZero = (n: number) => (Object.is(n, -0) ? 0 : n);
  return {
    revenuePct: normalizeNegZero(
      Math.round(
        clampNumber(
          shocks.revenuePct,
          STRESS_SHOCK_BOUNDS.revenuePct.uiMin,
          STRESS_SHOCK_BOUNDS.revenuePct.uiMax,
        ),
      ),
    ),
    grossMarginPp: normalizeNegZero(
      Math.round(
        clampNumber(
          shocks.grossMarginPp,
          STRESS_SHOCK_BOUNDS.grossMarginPp.uiMin,
          STRESS_SHOCK_BOUNDS.grossMarginPp.uiMax,
        ),
      ),
    ),
    interestRateBps: normalizeNegZero(
      Math.round(
        clampNumber(
          shocks.interestRateBps,
          STRESS_SHOCK_BOUNDS.interestRateBps.uiMin,
          STRESS_SHOCK_BOUNDS.interestRateBps.uiMax,
        ),
      ),
    ),
    fxDepreciationPct: normalizeNegZero(
      Math.round(
        clampNumber(
          shocks.fxDepreciationPct,
          STRESS_SHOCK_BOUNDS.fxDepreciationPct.uiMin,
          STRESS_SHOCK_BOUNDS.fxDepreciationPct.uiMax,
        ),
      ),
    ),
    dsoShockDays: normalizeNegZero(
      Math.round(
        clampNumber(
          safeDso,
          STRESS_SHOCK_BOUNDS.dsoShockDays.uiMin,
          STRESS_SHOCK_BOUNDS.dsoShockDays.uiMax,
        ),
      ),
    ),
    dioShockDays: normalizeNegZero(
      Math.round(
        clampNumber(
          safeDio,
          STRESS_SHOCK_BOUNDS.dioShockDays.uiMin,
          STRESS_SHOCK_BOUNDS.dioShockDays.uiMax,
        ),
      ),
    ),
  };
}

function sanitizeStressTickers(
  raw: readonly string[] | null | undefined,
): string[] | null {
  if (!raw || raw.length === 0) return null;
  const seen = new Set<string>();
  const cleaned: string[] = [];
  for (const item of raw) {
    const normalized = normalizeCompanyTicker(item);
    if (!normalized || !isValidCompanyTicker(normalized) || seen.has(normalized)) {
      continue;
    }
    seen.add(normalized);
    cleaned.push(normalized);
  }
  return cleaned.length > 0 ? cleaned : null;
}

export function buildStressScenarioRequest(
  shocks: StressUiShocks,
  opts: {
    readonly scope: StatementScope;
    readonly periodType: PeriodType;
    readonly periodEndDate?: string | null;
    readonly scenarioName?: string;
    readonly referenceIcrs?: Readonly<Record<string, number | null>> | null;
    readonly tickers?: readonly string[] | null;
    readonly topN?: number;
  },
): StressScenarioRequest {
  const safeName = (opts.scenarioName ?? "Custom Stress").trim().slice(0, 120) || "Custom Stress";
  const sanitizedRef = sanitizeReferenceIcrs(opts.referenceIcrs);
  const sanitizedTickers = sanitizeStressTickers(opts.tickers);
  const clampedTopN = Math.min(200, Math.max(1, Math.round(opts.topN ?? 50)));
  const clamped = clampStressUiShocks(shocks);

  const req: StressScenarioRequest = {
    scenario_name: safeName,
    statement_scope: opts.scope,
    period_type: opts.periodType,
    period_end_date: opts.periodEndDate?.trim() || null,
    revenue_shock_pct: toBoundedDecimal(
      clamped.revenuePct,
      STRESS_SHOCK_BOUNDS.revenuePct.decimalMin,
      STRESS_SHOCK_BOUNDS.revenuePct.decimalMax,
    ),
    gross_margin_shock_pp: toBoundedDecimal(
      clamped.grossMarginPp,
      STRESS_SHOCK_BOUNDS.grossMarginPp.decimalMin,
      STRESS_SHOCK_BOUNDS.grossMarginPp.decimalMax,
    ),
    interest_rate_shock_bps: clamped.interestRateBps,
    dso_shock_days: clamped.dsoShockDays,
    dio_shock_days: clamped.dioShockDays,
    fx_depreciation_pct: toBoundedDecimal(
      clamped.fxDepreciationPct,
      STRESS_SHOCK_BOUNDS.fxDepreciationPct.decimalMin,
      STRESS_SHOCK_BOUNDS.fxDepreciationPct.decimalMax,
    ),
    top_n: clampedTopN,
    reference_icrs: sanitizedRef,
  };

  if (sanitizedTickers) {
    return { ...req, tickers: sanitizedTickers };
  }
  return req;
}

export interface StressSectorDeltaRow {
  readonly icbCodeLevel2: string;
  readonly icbNameLevel2: string;
  readonly debtAtRiskPctA: number;
  readonly debtAtRiskPctB: number;
  readonly debtAtRiskPctDelta: number;
  readonly debtAtRiskVndA: number;
  readonly debtAtRiskVndB: number;
  readonly debtAtRiskVndDelta: number;
  readonly newlyDistressedA: number;
  readonly newlyDistressedB: number;
  readonly newlyDistressedDelta: number;
}

export type StressIssuerDiffStatus = "ADDED_IN_B" | "REMOVED_IN_B" | "BOTH";

export interface StressIssuerDeltaRow {
  readonly ticker: string;
  readonly companyNameVn: string;
  readonly icbCodeLevel2: string | null;
  readonly icbNameLevel2: string;
  readonly status: StressIssuerDiffStatus;
  readonly totalDebt: number | null;
  readonly icrBaseline: number | null;
  readonly icrA: number | null;
  readonly icrB: number | null;
}

export interface StressScenarioDiffSummary {
  readonly scopeMismatch: boolean;
  readonly debtAtRiskPctA: number;
  readonly debtAtRiskPctB: number;
  readonly debtAtRiskPctDelta: number;
  readonly debtAtRiskVndA: number;
  readonly debtAtRiskVndB: number;
  readonly debtAtRiskVndDelta: number;
  readonly newlyCountA: number;
  readonly newlyCountB: number;
  readonly newlyDelta: number;
  readonly addedCount: number;
  readonly resolvedCount: number;
  readonly sectorDeltas: readonly StressSectorDeltaRow[];
  readonly issuerDeltas: readonly StressIssuerDeltaRow[];
}

export function computeStressScenarioDiff(
  scenarioA: StressTestResponse,
  scenarioB: StressTestResponse,
): StressScenarioDiffSummary {
  const debtAtRiskVndA = scenarioA.total_debt_sum * scenarioA.stressed_debt_at_risk_pct;
  const debtAtRiskVndB = scenarioB.total_debt_sum * scenarioB.stressed_debt_at_risk_pct;
  const newlyCountA = scenarioA.total_newly_distressed ?? scenarioA.newly_distressed_count;
  const newlyCountB = scenarioB.total_newly_distressed ?? scenarioB.newly_distressed_count;

  const sectorMapA = new Map(scenarioA.sector_summary.map((s) => [s.icb_code_level2, s]));
  const sectorMapB = new Map(scenarioB.sector_summary.map((s) => [s.icb_code_level2, s]));
  const allCodes = Array.from(new Set([...sectorMapA.keys(), ...sectorMapB.keys()]));

  const sectorDeltas: StressSectorDeltaRow[] = allCodes
    .map((code) => {
      const a = sectorMapA.get(code);
      const b = sectorMapB.get(code);
      const pctA = a?.stressed_debt_at_risk_pct ?? 0;
      const pctB = b?.stressed_debt_at_risk_pct ?? 0;
      const vndA = (a?.total_debt_sum ?? 0) * pctA;
      const vndB = (b?.total_debt_sum ?? 0) * pctB;
      const nA = a?.newly_distressed_count ?? 0;
      const nB = b?.newly_distressed_count ?? 0;
      return {
        icbCodeLevel2: code,
        icbNameLevel2: b?.icb_name_level2 ?? a?.icb_name_level2 ?? code,
        debtAtRiskPctA: pctA,
        debtAtRiskPctB: pctB,
        debtAtRiskPctDelta: pctB - pctA,
        debtAtRiskVndA: vndA,
        debtAtRiskVndB: vndB,
        debtAtRiskVndDelta: vndB - vndA,
        newlyDistressedA: nA,
        newlyDistressedB: nB,
        newlyDistressedDelta: nB - nA,
      };
    })
    .sort((x, y) => {
      const diff = Math.abs(y.debtAtRiskPctDelta) - Math.abs(x.debtAtRiskPctDelta);
      return Math.abs(diff) > 1e-9 ? diff : y.debtAtRiskPctB - x.debtAtRiskPctB;
    });

  const lookupA = new Map<string, StressIssuerItem>();
  for (const it of [...scenarioA.top_stressed_issuers, ...scenarioA.newly_distressed_issuers]) {
    lookupA.set(it.ticker, it);
  }
  const lookupB = new Map<string, StressIssuerItem>();
  for (const it of [...scenarioB.top_stressed_issuers, ...scenarioB.newly_distressed_issuers]) {
    lookupB.set(it.ticker, it);
  }

  const newlySetA = new Set(scenarioA.newly_distressed_issuers.map((it) => it.ticker));
  const newlySetB = new Set(scenarioB.newly_distressed_issuers.map((it) => it.ticker));
  const unionTickers = Array.from(new Set([...newlySetA, ...newlySetB]));
  let addedCount = 0;
  let resolvedCount = 0;
  const order: Record<StressIssuerDiffStatus, number> = { ADDED_IN_B: 0, REMOVED_IN_B: 1, BOTH: 2 };

  const issuerDeltas: StressIssuerDeltaRow[] = unionTickers
    .map((ticker) => {
      const inA = newlySetA.has(ticker);
      const inB = newlySetB.has(ticker);
      let status: StressIssuerDiffStatus = "BOTH";
      if (inB && !inA) {
        status = "ADDED_IN_B";
        addedCount += 1;
      } else if (inA && !inB) {
        status = "REMOVED_IN_B";
        resolvedCount += 1;
      }
      const itemA = lookupA.get(ticker);
      const itemB = lookupB.get(ticker);
      const icrA =
        scenarioA.issuer_icrs && Object.prototype.hasOwnProperty.call(scenarioA.issuer_icrs, ticker)
          ? (scenarioA.issuer_icrs[ticker] ?? null)
          : (itemA?.stressed_interest_coverage ?? itemB?.scenario_a_icr ?? null);
      const icrB =
        itemB?.stressed_interest_coverage ??
        (scenarioB.issuer_icrs && Object.prototype.hasOwnProperty.call(scenarioB.issuer_icrs, ticker)
          ? (scenarioB.issuer_icrs[ticker] ?? null)
          : null);
      return {
        ticker,
        companyNameVn: itemB?.company_name_vn ?? itemA?.company_name_vn ?? ticker,
        icbCodeLevel2: itemB?.icb_code_level2 ?? itemA?.icb_code_level2 ?? null,
        icbNameLevel2: itemB?.icb_name_level2 ?? itemA?.icb_name_level2 ?? "—",
        status,
        totalDebt: itemB?.total_debt ?? itemA?.total_debt ?? null,
        icrBaseline: itemB?.interest_coverage ?? itemA?.interest_coverage ?? null,
        icrA,
        icrB,
      };
    })
    .sort((x, y) => {
      const ord = order[x.status] - order[y.status];
      return ord !== 0 ? ord : (y.totalDebt ?? 0) - (x.totalDebt ?? 0);
    });

  const scopeMismatch =
    scenarioA.statement_scope !== scenarioB.statement_scope ||
    scenarioA.period_type !== scenarioB.period_type ||
    (scenarioA.period_end_date ?? null) !== (scenarioB.period_end_date ?? null) ||
    scenarioA.total_issuers_evaluated !== scenarioB.total_issuers_evaluated;

  return {
    scopeMismatch,
    debtAtRiskPctA: scenarioA.stressed_debt_at_risk_pct,
    debtAtRiskPctB: scenarioB.stressed_debt_at_risk_pct,
    debtAtRiskPctDelta: scenarioB.stressed_debt_at_risk_pct - scenarioA.stressed_debt_at_risk_pct,
    debtAtRiskVndA,
    debtAtRiskVndB,
    debtAtRiskVndDelta: debtAtRiskVndB - debtAtRiskVndA,
    newlyCountA,
    newlyCountB,
    newlyDelta: newlyCountB - newlyCountA,
    addedCount,
    resolvedCount,
    sectorDeltas,
    issuerDeltas,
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
