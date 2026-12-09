import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import { apiRequest } from "@/api/client";
import { useSession } from "@/auth/session-provider";
import type { PeriodType, StatementScope } from "@/context/global-context";
import type { components } from "@/types/api.generated";
import { formatPeriodLabelVi } from "@/utils/format-vn";

type Schemas = components["schemas"];

export type SnapshotOverviewResponse = Schemas["SnapshotOverviewResponse"];
export type SectorRiskSummaryResponse = Schemas["SectorRiskSummaryResponse"];
export type SectorRiskItem = Schemas["SectorRiskItem"];
export type MarketChangesResponse = Schemas["MarketChangesResponse"];
export type MarketChangeItem = Schemas["MarketChangeItem"];
export type WorkspaceHandoffResponse = Schemas["WorkspaceHandoffResponse"];
export type WorkspaceHandoffUpdateRequest = Schemas["WorkspaceHandoffUpdateRequest"];

export const HANDOFF_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;
export const DEFAULT_MARKET_CHANGES_LIMIT = 10;
export const WORKSPACE_HANDOFF_QUERY_KEY = ["workspace", "handoff"] as const;

export interface OverviewContextParams {
  readonly scope: StatementScope;
  readonly periodType: PeriodType;
  readonly periodEndDate?: string | null;
  readonly enabled?: boolean;
}

export interface MarketChangesQueryParams {
  readonly scope: StatementScope;
  readonly periodType: PeriodType;
  readonly enabled?: boolean;
  readonly limit?: number;
  readonly tickers?: readonly string[] | null;
}

export function buildMarketOverviewQueryKey(
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate?: string | null,
) {
  return ["overview", "snapshot", scope, periodType, periodEndDate ?? "latest"] as const;
}

export function buildSectorRiskSummaryQueryKey(
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate?: string | null,
) {
  return ["sectors", "risk-summary", scope, periodType, periodEndDate ?? "latest"] as const;
}

export function buildMarketChangesQueryKey(
  scope: StatementScope,
  periodType: PeriodType,
  limit: number = DEFAULT_MARKET_CHANGES_LIMIT,
  tickersKey: string = "all",
) {
  return [
    "market-changes",
    scope,
    periodType,
    limit,
    tickersKey,
  ] as const;
}

export function buildSectorRiskSummaryPath(
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate?: string | null,
): string {
  const params = new URLSearchParams();
  params.set("statement_scope", scope);
  params.set("period_type", periodType);
  const cleanedDate = typeof periodEndDate === "string" ? periodEndDate.trim() : "";
  if (cleanedDate) {
    params.set("period_end_date", cleanedDate);
  }
  return `/api/v2/sectors/risk-summary?${params.toString()}`;
}

export function buildMarketChangesPath(
  scope: StatementScope,
  periodType: PeriodType,
  limit: number = DEFAULT_MARKET_CHANGES_LIMIT,
  tickers?: readonly string[] | null,
): string {
  const params = new URLSearchParams();
  params.set("statement_scope", scope);
  params.set("period_type", periodType);
  params.set("limit", String(limit));
  if (tickers && tickers.length > 0) {
    const cleanedTickers = tickers
      .map((t) => t.trim().toUpperCase())
      .filter((t) => t.length > 0)
      .join(",");
    if (cleanedTickers) {
      params.set("tickers", cleanedTickers);
    }
  }
  return `/api/v2/market/changes?${params.toString()}`;
}

export async function fetchMarketOverview(
  signal?: AbortSignal,
): Promise<SnapshotOverviewResponse> {
  return apiRequest<SnapshotOverviewResponse>("/api/v1/snapshot/overview", { signal });
}

export async function fetchSectorRiskSummary(
  scope: StatementScope,
  periodType: PeriodType,
  periodEndDate?: string | null,
  signal?: AbortSignal,
): Promise<SectorRiskSummaryResponse> {
  return apiRequest<SectorRiskSummaryResponse>(
    buildSectorRiskSummaryPath(scope, periodType, periodEndDate),
    { signal },
  );
}

export async function fetchMarketChanges(
  scope: StatementScope,
  periodType: PeriodType,
  limit: number = DEFAULT_MARKET_CHANGES_LIMIT,
  tickers?: readonly string[] | null,
  signal?: AbortSignal,
): Promise<MarketChangesResponse> {
  return apiRequest<MarketChangesResponse>(
    buildMarketChangesPath(scope, periodType, limit, tickers),
    { signal },
  );
}

export async function fetchWorkspaceHandoff(
  signal?: AbortSignal,
): Promise<WorkspaceHandoffResponse | null> {
  return apiRequest<WorkspaceHandoffResponse | null>(
    "/api/v3/workspace/handoff",
    { signal },
    { skipSnapshotPin: true },
  );
}

export async function dismissWorkspaceHandoff(): Promise<WorkspaceHandoffResponse> {
  const payload: WorkspaceHandoffUpdateRequest = {
    route: "/",
    ticker: null,
    tab: null,
    period: null,
    scope: null,
    source_device: "mobile",
  };
  return apiRequest<WorkspaceHandoffResponse>(
    "/api/v3/workspace/handoff",
    {
      method: "PUT",
      body: JSON.stringify(payload),
    },
    { skipSnapshotPin: true },
  );
}

export function isHandoffFreshFromWeb(
  handoff: WorkspaceHandoffResponse | null | undefined,
): handoff is WorkspaceHandoffResponse {
  if (!handoff || handoff.source_device !== "web") {
    return false;
  }
  const hasTicker = Boolean(handoff.ticker && handoff.ticker.trim().length > 0);
  const cleanRoute = handoff.route ? handoff.route.trim() : "";
  if (!hasTicker && (!cleanRoute || cleanRoute === "/")) {
    return false;
  }
  const updatedMs = Date.parse(handoff.updated_at);
  if (!Number.isFinite(updatedMs)) {
    return false;
  }
  return Date.now() - updatedMs <= HANDOFF_MAX_AGE_MS;
}

export interface WorkspaceHandoffContextActions {
  readonly setLastTicker: (ticker: string) => void;
  readonly setScope: (scope: StatementScope) => void;
  readonly setPeriod: (periodEndDate: string | null, periodLabel?: string) => void;
  readonly setPeriodType: (periodType: PeriodType) => void;
}

export function applyWorkspaceHandoffContext(
  handoff: WorkspaceHandoffResponse,
  actions: WorkspaceHandoffContextActions,
  currentPeriodType: PeriodType,
): void {
  const ticker = handoff.ticker?.trim().toUpperCase() ?? "";
  if (ticker) {
    actions.setLastTicker(ticker);
  }
  if (handoff.scope === "CONSOLIDATED" || handoff.scope === "SEPARATE") {
    actions.setScope(handoff.scope);
  }

  const rawPeriod = handoff.period?.trim() ?? "";
  if (!rawPeriod) {
    actions.setPeriod(null);
    return;
  }

  const prefixedMatch = rawPeriod.match(/^(ANNUAL|QUARTER):(\d{4}-\d{2}-\d{2})$/i);
  if (prefixedMatch) {
    const resolvedType = prefixedMatch[1].toUpperCase() as PeriodType;
    const resolvedDate = prefixedMatch[2];
    actions.setPeriodType(resolvedType);
    actions.setPeriod(resolvedDate, formatPeriodLabelVi(resolvedDate, resolvedType));
    return;
  }

  const upper = rawPeriod.toUpperCase();
  if (upper === "ANNUAL" || upper === "QUARTER") {
    actions.setPeriodType(upper);
    actions.setPeriod(null);
    return;
  }

  if (/^\d{4}-\d{2}-\d{2}$/.test(rawPeriod)) {
    actions.setPeriod(rawPeriod, formatPeriodLabelVi(rawPeriod, currentPeriodType));
  }
}

export function useMarketOverviewQuery(
  params: OverviewContextParams,
): UseQueryResult<SnapshotOverviewResponse> {
  const { scope, periodType, periodEndDate = null, enabled = true } = params;
  return useQuery<SnapshotOverviewResponse>({
    queryKey: buildMarketOverviewQueryKey(scope, periodType, periodEndDate),
    queryFn: ({ signal }) => fetchMarketOverview(signal),
    staleTime: 60_000,
    enabled,
  });
}

export function useSectorRiskSummaryQuery(
  params: OverviewContextParams,
): UseQueryResult<SectorRiskSummaryResponse> {
  const { scope, periodType, periodEndDate = null, enabled = true } = params;
  return useQuery<SectorRiskSummaryResponse>({
    queryKey: buildSectorRiskSummaryQueryKey(scope, periodType, periodEndDate),
    queryFn: ({ signal }) =>
      fetchSectorRiskSummary(scope, periodType, periodEndDate, signal),
    staleTime: 60_000,
    enabled,
  });
}

export function useMarketChangesQuery(
  params: MarketChangesQueryParams,
): UseQueryResult<MarketChangesResponse> {
  const {
    scope,
    periodType,
    limit = DEFAULT_MARKET_CHANGES_LIMIT,
    tickers = null,
    enabled = true,
  } = params;
  const tickersKey =
    tickers && tickers.length > 0
      ? tickers.map((t) => t.trim().toUpperCase()).filter(Boolean).sort().join(",")
      : "all";

  return useQuery<MarketChangesResponse>({
    queryKey: buildMarketChangesQueryKey(scope, periodType, limit, tickersKey),
    queryFn: ({ signal }) =>
      fetchMarketChanges(scope, periodType, limit, tickers, signal),
    staleTime: 60_000,
    enabled,
  });
}

export function useWorkspaceHandoffQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<WorkspaceHandoffResponse | null> {
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";

  return useQuery<WorkspaceHandoffResponse | null>({
    queryKey: WORKSPACE_HANDOFF_QUERY_KEY,
    queryFn: ({ signal }) => fetchWorkspaceHandoff(signal),
    staleTime: 30_000,
    enabled: isAuthenticated && (options?.enabled ?? true),
  });
}

export function useDismissHandoff(): UseMutationResult<
  WorkspaceHandoffResponse,
  Error,
  void
> {
  const queryClient = useQueryClient();

  return useMutation<WorkspaceHandoffResponse, Error, void>({
    mutationFn: dismissWorkspaceHandoff,
    onSuccess: (updated) => {
      queryClient.setQueryData<WorkspaceHandoffResponse | null>(
        WORKSPACE_HANDOFF_QUERY_KEY,
        updated,
      );
    },
  });
}
