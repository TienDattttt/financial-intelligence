import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import { apiRequest } from "@/api/client";
import {
  WORKSPACE_HANDOFF_QUERY_KEY,
  type WorkspaceHandoffResponse,
  type WorkspaceHandoffUpdateRequest,
} from "@/api/queries/overview";
import { useSession } from "@/auth/session-provider";
import { isCatalogRatioName, type CatalogRatioName } from "@/compliance/ratio-lineage-catalog";
import { useGlobalContext, type PeriodType, type StatementScope } from "@/context/global-context";

import type {
  AnomalyDriversResponse,
  CompanyBenchmarksResponse,
  CompanyBenchmarksSummaryResponse,
  CompanyBondSignalsResponse,
  CompanyFilingsResponse,
  CompanyMarketOverlayResponse,
  CompanyProfileResponse,
  CompanyStatementsResponse,
  PeriodView,
  RatioLineageResponse,
  StatementPeriodItem,
  StatementType,
  SuggestedPeersResponse,
} from "./company-types";

export * from "./company-types";

const TICKER_FORMAT_RE = /^[A-Z0-9]{1,10}$/;

export function normalizeCompanyTicker(raw: string | null | undefined): string {
  return typeof raw === "string" ? raw.trim().toUpperCase() : "";
}

export function isValidCompanyTicker(raw: string | null | undefined): boolean {
  return TICKER_FORMAT_RE.test(normalizeCompanyTicker(raw));
}

export function resolveProfilePeriodView(
  periodType: PeriodType,
  override?: PeriodView,
): PeriodView {
  if (override) return override;
  return periodType === "ANNUAL" ? "Annual" : "TTM";
}

export function selectActiveStatementPeriod(
  periods: readonly StatementPeriodItem[] | null | undefined,
  preferredPeriodEndDate?: string | null,
): StatementPeriodItem | null {
  if (!periods || periods.length === 0) return null;
  if (preferredPeriodEndDate) {
    const exact = periods.find((item) => item.period_end_date === preferredPeriodEndDate);
    if (exact) return exact;
  }
  let latest = periods[0] ?? null;
  for (let i = 1; i < periods.length; i += 1) {
    const candidate = periods[i];
    if (candidate && latest && candidate.period_end_date.localeCompare(latest.period_end_date) > 0) {
      latest = candidate;
    }
  }
  return latest;
}

function buildCompanyUrl(
  version: "v1" | "v2" | "v3",
  ticker: string,
  suffix: string,
  entries: readonly (readonly [string, string | number | boolean | null | undefined])[],
): string {
  const params = new URLSearchParams();
  for (const [key, value] of entries) {
    if (value === undefined || value === null) continue;
    const strVal = typeof value === "string" ? value.trim() : String(value);
    if (strVal.length > 0) {
      params.append(key, strVal);
    }
  }
  const qs = params.toString();
  const encoded = encodeURIComponent(normalizeCompanyTicker(ticker));
  const base = `/api/${version}/companies/${encoded}/${suffix}`;
  return qs ? `${base}?${qs}` : base;
}

export function buildCompanyProfileQueryKey(
  ticker: string,
  scope: StatementScope,
  periodView: PeriodView,
) {
  return ["company", "profile", normalizeCompanyTicker(ticker), scope, periodView] as const;
}

export const MAX_UI_STATEMENT_PERIODS = 8;

export function clampStatementPeriodsLimit(periodsLimit: number = MAX_UI_STATEMENT_PERIODS): number {
  if (!Number.isFinite(periodsLimit)) {
    return MAX_UI_STATEMENT_PERIODS;
  }
  return Math.min(MAX_UI_STATEMENT_PERIODS, Math.max(1, Math.trunc(periodsLimit)));
}

export function buildCompanyStatementsQueryKey(
  ticker: string,
  statementType: StatementType,
  scope: StatementScope,
  periodType: PeriodType,
  periodsLimit: number = MAX_UI_STATEMENT_PERIODS,
) {
  return [
    "company",
    "statements",
    normalizeCompanyTicker(ticker),
    statementType,
    scope,
    periodType,
    clampStatementPeriodsLimit(periodsLimit),
  ] as const;
}

export function buildCompanyBenchmarksQueryKey(
  ticker: string,
  metricName: CatalogRatioName,
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate: string | null = null,
  includeHistory: boolean = true,
  peerLimit: number = 200,
) {
  return [
    "company",
    "benchmarks",
    normalizeCompanyTicker(ticker),
    metricName,
    scope,
    periodType,
    periodEndDate ?? "latest",
    includeHistory,
    peerLimit,
  ] as const;
}

export function buildCompanyBenchmarksSummaryQueryKey(
  ticker: string,
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate: string | null = null,
  metrics: readonly CatalogRatioName[] | null = null,
) {
  const metricsKey =
    metrics && metrics.length > 0 ? [...metrics].sort().join(",") : "core";
  return [
    "company",
    "benchmarks-summary",
    normalizeCompanyTicker(ticker),
    scope,
    periodType,
    periodEndDate ?? "latest",
    metricsKey,
  ] as const;
}

export function buildCompanyFilingsQueryKey(
  ticker: string,
  scope: StatementScope | null = null,
  limit: number = 100,
) {
  return [
    "company",
    "filings",
    normalizeCompanyTicker(ticker),
    scope ?? "ALL",
    limit,
  ] as const;
}

export function buildRatioLineageQueryKey(
  ticker: string,
  ratioName: CatalogRatioName,
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate: string | null = null,
) {
  return [
    "company",
    "lineage",
    normalizeCompanyTicker(ticker),
    ratioName,
    scope,
    periodType,
    periodEndDate ?? "latest",
  ] as const;
}

export function buildCompanyBondSignalsQueryKey(
  ticker: string,
  scope: StatementScope,
  asOf: string | null = null,
) {
  return ["company", "bond-signals", normalizeCompanyTicker(ticker), scope, asOf ?? "latest"] as const;
}

export function buildCompanyMarketOverlayQueryKey(
  ticker: string,
  scope: StatementScope,
  asOf: string | null = null,
) {
  return [
    "company",
    "market-overlay",
    normalizeCompanyTicker(ticker),
    scope,
    asOf ?? "latest",
  ] as const;
}

export function buildCompanySuggestedPeersQueryKey(
  ticker: string,
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate: string | null = null,
  limit: number = 10,
) {
  return [
    "company",
    "suggested-peers",
    normalizeCompanyTicker(ticker),
    scope,
    periodType,
    periodEndDate ?? "latest",
    limit,
  ] as const;
}

export function buildCompanyAnomalyDriversQueryKey(
  ticker: string,
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate: string | null = null,
  topK: number = 5,
) {
  return [
    "company",
    "anomaly-drivers",
    normalizeCompanyTicker(ticker),
    scope,
    periodType,
    periodEndDate ?? "latest",
    topK,
  ] as const;
}

export function buildCompanyProfilePath(
  ticker: string,
  scope: StatementScope,
  periodView: PeriodView,
): string {
  return buildCompanyUrl("v1", ticker, "profile", [
    ["statement_scope", scope],
    ["period_view", periodView],
  ]);
}

export function buildCompanyStatementsPath(
  ticker: string,
  statementType: StatementType,
  scope: StatementScope,
  periodType: PeriodType,
  periodsLimit: number = MAX_UI_STATEMENT_PERIODS,
): string {
  return buildCompanyUrl("v2", ticker, "statements", [
    ["statement_type", statementType],
    ["statement_scope", scope],
    ["period_type", periodType],
    ["periods_limit", clampStatementPeriodsLimit(periodsLimit)],
  ]);
}

export function buildCompanyBenchmarksPath(
  ticker: string,
  metricName: CatalogRatioName,
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate?: string | null,
  includeHistory: boolean = true,
  peerLimit: number = 200,
): string {
  return buildCompanyUrl("v1", ticker, "benchmarks", [
    ["metric_name", metricName],
    ["statement_scope", scope],
    ["period_type", periodType],
    ["period_end_date", periodEndDate],
    ["include_history", includeHistory],
    ["peer_limit", peerLimit],
  ]);
}

export function buildCompanyBenchmarksSummaryPath(
  ticker: string,
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate?: string | null,
  metrics?: readonly CatalogRatioName[] | null,
): string {
  const entries: [string, string | null | undefined][] = [
    ["statement_scope", scope],
    ["period_type", periodType],
    ["period_end_date", periodEndDate],
  ];
  if (metrics && metrics.length > 0) {
    for (const metric of metrics) {
      if (isCatalogRatioName(metric)) {
        entries.push(["metrics", metric]);
      }
    }
  }
  return buildCompanyUrl("v2", ticker, "benchmarks/summary", entries);
}

export function buildCompanyFilingsPath(
  ticker: string,
  scope?: StatementScope | null,
  limit: number = 100,
): string {
  return buildCompanyUrl("v2", ticker, "filings", [
    ["statement_scope", scope],
    ["limit", limit],
  ]);
}

export function buildRatioLineagePath(
  ticker: string,
  ratioName: CatalogRatioName,
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate?: string | null,
): string {
  if (!isCatalogRatioName(ratioName)) {
    throw new Error(`Ratio '${String(ratioName)}' is not in RATIO_LINEAGE_CATALOG.`);
  }
  return buildCompanyUrl("v1", ticker, "lineage", [
    ["ratio_name", ratioName],
    ["statement_scope", scope],
    ["period_type", periodType],
    ["period_end_date", periodEndDate],
  ]);
}

export function buildCompanyBondSignalsPath(
  ticker: string,
  scope: StatementScope,
  asOf?: string | null,
): string {
  return buildCompanyUrl("v3", ticker, "bond-signals", [
    ["statement_scope", scope],
    ["as_of", asOf],
  ]);
}

export function buildCompanyMarketOverlayPath(
  ticker: string,
  scope: StatementScope,
  asOf?: string | null,
): string {
  return buildCompanyUrl("v2", ticker, "market-overlay", [
    ["statement_scope", scope],
    ["as_of", asOf],
  ]);
}

export function buildCompanySuggestedPeersPath(
  ticker: string,
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate?: string | null,
  limit: number = 10,
): string {
  return buildCompanyUrl("v3", ticker, "suggested-peers", [
    ["statement_scope", scope],
    ["period_type", periodType],
    ["period_end_date", periodEndDate],
    ["limit", limit],
  ]);
}

export function buildCompanyAnomalyDriversPath(
  ticker: string,
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate?: string | null,
  topK: number = 5,
): string {
  return buildCompanyUrl("v3", ticker, "anomaly-drivers", [
    ["statement_scope", scope],
    ["period_type", periodType],
    ["period_end_date", periodEndDate],
    ["top_k", topK],
  ]);
}

export function buildCompanyXlsxExportPath(
  ticker: string,
  opts: {
    readonly scope: StatementScope;
    readonly periodType: PeriodType;
    readonly periodsLimit?: number;
    readonly periodEndDate?: string | null;
  },
): string {
  const params = new URLSearchParams();
  params.append("statement_scope", opts.scope);
  params.append("period_type", opts.periodType);
  if (typeof opts.periodsLimit === "number" && Number.isFinite(opts.periodsLimit)) {
    params.append("periods_limit", String(Math.max(1, Math.round(opts.periodsLimit))));
  }
  const endDate = opts.periodEndDate?.trim();
  if (endDate) {
    params.append("period_end_date", endDate);
  }
  const encoded = encodeURIComponent(normalizeCompanyTicker(ticker));
  return `/api/v3/exports/companies/${encoded}.xlsx?${params.toString()}`;
}

export async function fetchCompanyProfile(
  ticker: string,
  opts: { readonly scope: StatementScope; readonly periodView: PeriodView },
  signal?: AbortSignal,
): Promise<CompanyProfileResponse> {
  return apiRequest<CompanyProfileResponse>(
    buildCompanyProfilePath(ticker, opts.scope, opts.periodView),
    { signal },
  );
}

export async function fetchCompanyStatements(
  ticker: string,
  opts: {
    readonly statementType: StatementType;
    readonly scope: StatementScope;
    readonly periodType: PeriodType;
    readonly periodsLimit?: number;
  },
  signal?: AbortSignal,
): Promise<CompanyStatementsResponse> {
  return apiRequest<CompanyStatementsResponse>(
    buildCompanyStatementsPath(
      ticker,
      opts.statementType,
      opts.scope,
      opts.periodType,
      opts.periodsLimit ?? 8,
    ),
    { signal },
  );
}

export async function fetchCompanyBenchmarks(
  ticker: string,
  opts: {
    readonly metricName: CatalogRatioName;
    readonly scope: StatementScope;
    readonly periodType: PeriodType;
    readonly periodEndDate?: string | null;
    readonly includeHistory?: boolean;
    readonly peerLimit?: number;
  },
  signal?: AbortSignal,
): Promise<CompanyBenchmarksResponse> {
  if (!isCatalogRatioName(opts.metricName)) {
    throw new Error(`Metric '${String(opts.metricName)}' is not in RATIO_LINEAGE_CATALOG.`);
  }
  return apiRequest<CompanyBenchmarksResponse>(
    buildCompanyBenchmarksPath(
      ticker,
      opts.metricName,
      opts.scope,
      opts.periodType,
      opts.periodEndDate,
      opts.includeHistory ?? true,
      opts.peerLimit ?? 200,
    ),
    { signal },
  );
}

export async function fetchCompanyBenchmarksSummary(
  ticker: string,
  opts: {
    readonly scope: StatementScope;
    readonly periodType: PeriodType;
    readonly periodEndDate?: string | null;
    readonly metrics?: readonly CatalogRatioName[] | null;
  },
  signal?: AbortSignal,
): Promise<CompanyBenchmarksSummaryResponse> {
  return apiRequest<CompanyBenchmarksSummaryResponse>(
    buildCompanyBenchmarksSummaryPath(
      ticker,
      opts.scope,
      opts.periodType,
      opts.periodEndDate,
      opts.metrics,
    ),
    { signal },
  );
}

export async function fetchCompanyFilings(
  ticker: string,
  opts?: { readonly scope?: StatementScope | null; readonly limit?: number },
  signal?: AbortSignal,
): Promise<CompanyFilingsResponse> {
  return apiRequest<CompanyFilingsResponse>(
    buildCompanyFilingsPath(ticker, opts?.scope ?? null, opts?.limit ?? 100),
    { signal },
  );
}

export async function fetchRatioLineage(
  ticker: string,
  opts: {
    readonly ratioName: CatalogRatioName;
    readonly statementScope: StatementScope;
    readonly periodType: PeriodType;
    readonly periodEndDate?: string | null;
  },
  signal?: AbortSignal,
): Promise<RatioLineageResponse> {
  if (!isValidCompanyTicker(ticker)) {
    throw new Error("Mã chứng khoán không hợp lệ.");
  }
  if (!isCatalogRatioName(opts.ratioName)) {
    throw new Error(`Chỉ số '${String(opts.ratioName)}' không thuộc danh mục truy xuất nguồn.`);
  }
  return apiRequest<RatioLineageResponse>(
    buildRatioLineagePath(
      ticker,
      opts.ratioName,
      opts.statementScope,
      opts.periodType,
      opts.periodEndDate,
    ),
    { signal },
  );
}

export async function fetchCompanyBondSignals(
  ticker: string,
  opts: { readonly scope: StatementScope; readonly asOf?: string | null },
  signal?: AbortSignal,
): Promise<CompanyBondSignalsResponse> {
  return apiRequest<CompanyBondSignalsResponse>(
    buildCompanyBondSignalsPath(ticker, opts.scope, opts.asOf),
    { signal },
  );
}

export async function fetchCompanyMarketOverlay(
  ticker: string,
  opts: { readonly scope: StatementScope; readonly asOf?: string | null },
  signal?: AbortSignal,
): Promise<CompanyMarketOverlayResponse> {
  return apiRequest<CompanyMarketOverlayResponse>(
    buildCompanyMarketOverlayPath(ticker, opts.scope, opts.asOf),
    { signal },
  );
}

export async function fetchCompanySuggestedPeers(
  ticker: string,
  opts: {
    readonly scope: StatementScope;
    readonly periodType: PeriodType;
    readonly periodEndDate?: string | null;
    readonly limit?: number;
  },
  signal?: AbortSignal,
): Promise<SuggestedPeersResponse> {
  return apiRequest<SuggestedPeersResponse>(
    buildCompanySuggestedPeersPath(
      ticker,
      opts.scope,
      opts.periodType,
      opts.periodEndDate,
      opts.limit ?? 10,
    ),
    { signal },
  );
}

export async function fetchCompanyAnomalyDrivers(
  ticker: string,
  opts: {
    readonly scope: StatementScope;
    readonly periodType: PeriodType;
    readonly periodEndDate?: string | null;
    readonly topK?: number;
  },
  signal?: AbortSignal,
): Promise<AnomalyDriversResponse> {
  return apiRequest<AnomalyDriversResponse>(
    buildCompanyAnomalyDriversPath(
      ticker,
      opts.scope,
      opts.periodType,
      opts.periodEndDate,
      opts.topK ?? 5,
    ),
    { signal },
  );
}

export async function updateWorkspaceHandoff(
  payload: WorkspaceHandoffUpdateRequest,
): Promise<WorkspaceHandoffResponse> {
  return apiRequest<WorkspaceHandoffResponse>(
    "/api/v3/workspace/handoff",
    { method: "PUT", body: JSON.stringify(payload) },
    { skipSnapshotPin: true },
  );
}

export function useCompanyProfileQuery(
  ticker: string,
  options?: {
    readonly scope?: StatementScope;
    readonly periodView?: PeriodView;
    readonly enabled?: boolean;
  },
): UseQueryResult<CompanyProfileResponse> {
  const ctx = useGlobalContext();
  const scope = options?.scope ?? ctx.scope;
  const periodView = resolveProfilePeriodView(ctx.periodType, options?.periodView);
  const validTicker = isValidCompanyTicker(ticker);

  return useQuery<CompanyProfileResponse>({
    queryKey: buildCompanyProfileQueryKey(ticker, scope, periodView),
    queryFn: ({ signal }) => fetchCompanyProfile(ticker, { scope, periodView }, signal),
    staleTime: 60_000,
    enabled: validTicker && (options?.enabled ?? true),
  });
}

export function useCompanyStatementsQuery(
  ticker: string,
  options: {
    readonly statementType: StatementType;
    readonly scope?: StatementScope;
    readonly periodType?: PeriodType;
    readonly periodsLimit?: number;
    readonly enabled?: boolean;
  },
): UseQueryResult<CompanyStatementsResponse> {
  const ctx = useGlobalContext();
  const scope = options.scope ?? ctx.scope;
  const periodType = options.periodType ?? ctx.periodType;
  const periodsLimit = options.periodsLimit ?? 8;

  return useQuery<CompanyStatementsResponse>({
    queryKey: buildCompanyStatementsQueryKey(
      ticker,
      options.statementType,
      scope,
      periodType,
      periodsLimit,
    ),
    queryFn: ({ signal }) =>
      fetchCompanyStatements(
        ticker,
        { statementType: options.statementType, scope, periodType, periodsLimit },
        signal,
      ),
    staleTime: 60_000,
    enabled: isValidCompanyTicker(ticker) && (options.enabled ?? true),
  });
}

export function useCompanyBenchmarksQuery(
  ticker: string,
  options: {
    readonly metricName: CatalogRatioName;
    readonly scope?: StatementScope;
    readonly periodType?: PeriodType;
    readonly periodEndDate?: string | null;
    readonly includeHistory?: boolean;
    readonly peerLimit?: number;
    readonly enabled?: boolean;
  },
): UseQueryResult<CompanyBenchmarksResponse> {
  const ctx = useGlobalContext();
  const scope = options.scope ?? ctx.scope;
  const periodType = options.periodType ?? ctx.periodType;
  const periodEndDate =
    options.periodEndDate !== undefined ? options.periodEndDate : ctx.periodEndDate;
  const includeHistory = options.includeHistory ?? true;
  const peerLimit = options.peerLimit ?? 200;

  return useQuery<CompanyBenchmarksResponse>({
    queryKey: buildCompanyBenchmarksQueryKey(
      ticker,
      options.metricName,
      scope,
      periodType,
      periodEndDate,
      includeHistory,
      peerLimit,
    ),
    queryFn: ({ signal }) =>
      fetchCompanyBenchmarks(
        ticker,
        {
          metricName: options.metricName,
          scope,
          periodType,
          periodEndDate,
          includeHistory,
          peerLimit,
        },
        signal,
      ),
    staleTime: 60_000,
    enabled:
      isValidCompanyTicker(ticker) &&
      isCatalogRatioName(options.metricName) &&
      (options.enabled ?? true),
  });
}

export function useCompanyBenchmarksSummaryQuery(
  ticker: string,
  options?: {
    readonly scope?: StatementScope;
    readonly periodType?: PeriodType;
    readonly periodEndDate?: string | null;
    readonly metrics?: readonly CatalogRatioName[] | null;
    readonly enabled?: boolean;
  },
): UseQueryResult<CompanyBenchmarksSummaryResponse> {
  const ctx = useGlobalContext();
  const scope = options?.scope ?? ctx.scope;
  const periodType = options?.periodType ?? ctx.periodType;
  const periodEndDate =
    options?.periodEndDate !== undefined ? options.periodEndDate : ctx.periodEndDate;
  const metrics = options?.metrics ?? null;

  return useQuery<CompanyBenchmarksSummaryResponse>({
    queryKey: buildCompanyBenchmarksSummaryQueryKey(
      ticker,
      scope,
      periodType,
      periodEndDate,
      metrics,
    ),
    queryFn: ({ signal }) =>
      fetchCompanyBenchmarksSummary(
        ticker,
        { scope, periodType, periodEndDate, metrics },
        signal,
      ),
    staleTime: 60_000,
    enabled: isValidCompanyTicker(ticker) && (options?.enabled ?? true),
  });
}

export function useCompanyFilingsQuery(
  ticker: string,
  options?: {
    readonly scope?: StatementScope | null;
    readonly limit?: number;
    readonly enabled?: boolean;
  },
): UseQueryResult<CompanyFilingsResponse> {
  const ctx = useGlobalContext();
  const scope = options?.scope !== undefined ? options.scope : ctx.scope;
  const limit = options?.limit ?? 100;

  return useQuery<CompanyFilingsResponse>({
    queryKey: buildCompanyFilingsQueryKey(ticker, scope, limit),
    queryFn: ({ signal }) => fetchCompanyFilings(ticker, { scope, limit }, signal),
    staleTime: 60_000,
    enabled: isValidCompanyTicker(ticker) && (options?.enabled ?? true),
  });
}

export function useRatioLineageQuery(
  ticker: string,
  ratioName: CatalogRatioName | null | undefined,
  options?: {
    readonly scope?: StatementScope;
    readonly periodType?: PeriodType;
    readonly periodEndDate?: string | null;
    readonly enabled?: boolean;
  },
): UseQueryResult<RatioLineageResponse> {
  const ctx = useGlobalContext();
  const scope = options?.scope ?? ctx.scope;
  const periodType = options?.periodType ?? ctx.periodType;
  const periodEndDate =
    options?.periodEndDate !== undefined ? options.periodEndDate : ctx.periodEndDate;
  const validRatio = isCatalogRatioName(ratioName);
  const safeRatioName: CatalogRatioName = validRatio ? ratioName : "roe_total";

  return useQuery<RatioLineageResponse>({
    queryKey: buildRatioLineageQueryKey(
      ticker,
      safeRatioName,
      scope,
      periodType,
      periodEndDate,
    ),
    queryFn: ({ signal }) =>
      fetchRatioLineage(
        ticker,
        {
          ratioName: safeRatioName,
          statementScope: scope,
          periodType,
          periodEndDate,
        },
        signal,
      ),
    staleTime: 60_000,
    enabled: isValidCompanyTicker(ticker) && validRatio && (options?.enabled ?? true),
  });
}

export function useCompanyBondSignalsQuery(
  ticker: string,
  options?: {
    readonly scope?: StatementScope;
    readonly asOf?: string | null;
    readonly enabled?: boolean;
  },
): UseQueryResult<CompanyBondSignalsResponse> {
  const ctx = useGlobalContext();
  const scope = options?.scope ?? ctx.scope;
  const asOf = options?.asOf !== undefined ? options.asOf : ctx.periodEndDate;

  return useQuery<CompanyBondSignalsResponse>({
    queryKey: buildCompanyBondSignalsQueryKey(ticker, scope, asOf),
    queryFn: ({ signal }) => fetchCompanyBondSignals(ticker, { scope, asOf }, signal),
    staleTime: 60_000,
    enabled: isValidCompanyTicker(ticker) && (options?.enabled ?? true),
  });
}

export function useCompanyMarketOverlayQuery(
  ticker: string,
  options?: {
    readonly scope?: StatementScope;
    readonly asOf?: string | null;
    readonly enabled?: boolean;
  },
): UseQueryResult<CompanyMarketOverlayResponse> {
  const ctx = useGlobalContext();
  const scope = options?.scope ?? ctx.scope;
  const asOf = options?.asOf !== undefined ? options.asOf : ctx.periodEndDate;

  return useQuery<CompanyMarketOverlayResponse>({
    queryKey: buildCompanyMarketOverlayQueryKey(ticker, scope, asOf),
    queryFn: ({ signal }) => fetchCompanyMarketOverlay(ticker, { scope, asOf }, signal),
    staleTime: 60_000,
    enabled: isValidCompanyTicker(ticker) && (options?.enabled ?? true),
  });
}

export function useCompanySuggestedPeersQuery(
  ticker: string,
  options?: {
    readonly scope?: StatementScope;
    readonly periodType?: PeriodType;
    readonly periodEndDate?: string | null;
    readonly limit?: number;
    readonly enabled?: boolean;
  },
): UseQueryResult<SuggestedPeersResponse> {
  const ctx = useGlobalContext();
  const scope = options?.scope ?? ctx.scope;
  const periodType = options?.periodType ?? ctx.periodType;
  const periodEndDate =
    options?.periodEndDate !== undefined ? options.periodEndDate : ctx.periodEndDate;
  const limit = options?.limit ?? 10;

  return useQuery<SuggestedPeersResponse>({
    queryKey: buildCompanySuggestedPeersQueryKey(
      ticker,
      scope,
      periodType,
      periodEndDate,
      limit,
    ),
    queryFn: ({ signal }) =>
      fetchCompanySuggestedPeers(
        ticker,
        { scope, periodType, periodEndDate, limit },
        signal,
      ),
    staleTime: 60_000,
    enabled: isValidCompanyTicker(ticker) && (options?.enabled ?? true),
  });
}

export function useCompanyAnomalyDriversQuery(
  ticker: string,
  options?: {
    readonly scope?: StatementScope;
    readonly periodType?: PeriodType;
    readonly periodEndDate?: string | null;
    readonly topK?: number;
    readonly enabled?: boolean;
  },
): UseQueryResult<AnomalyDriversResponse> {
  const ctx = useGlobalContext();
  const scope = options?.scope ?? ctx.scope;
  const periodType = options?.periodType ?? ctx.periodType;
  const periodEndDate =
    options?.periodEndDate !== undefined ? options.periodEndDate : ctx.periodEndDate;
  const topK = options?.topK ?? 5;

  return useQuery<AnomalyDriversResponse>({
    queryKey: buildCompanyAnomalyDriversQueryKey(
      ticker,
      scope,
      periodType,
      periodEndDate,
      topK,
    ),
    queryFn: ({ signal }) =>
      fetchCompanyAnomalyDrivers(
        ticker,
        { scope, periodType, periodEndDate, topK },
        signal,
      ),
    staleTime: 60_000,
    enabled: isValidCompanyTicker(ticker) && (options?.enabled ?? true),
  });
}

export function useUpdateWorkspaceHandoffMutation(): UseMutationResult<
  WorkspaceHandoffResponse | null,
  Error,
  WorkspaceHandoffUpdateRequest
> {
  const session = useSession();
  const queryClient = useQueryClient();

  return useMutation<WorkspaceHandoffResponse | null, Error, WorkspaceHandoffUpdateRequest>({
    mutationFn: async (payload) => {
      if (session.status !== "authenticated") {
        return null;
      }
      return updateWorkspaceHandoff(payload);
    },
    onSuccess: (updated) => {
      if (updated) {
        queryClient.setQueryData<WorkspaceHandoffResponse | null>(
          WORKSPACE_HANDOFF_QUERY_KEY,
          updated,
        );
      }
    },
  });
}
