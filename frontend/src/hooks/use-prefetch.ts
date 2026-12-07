"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import type { CompanyTab } from "@/components/company/CompanyHeader";
import { useAppState } from "@/components/providers/app-providers";
import { apiClient } from "@/lib/api-client";
import {
  filtersToApiQueryParams,
  parseScreenerFilters,
} from "@/lib/saved-screens-store";
import type { PeriodType, RatioName, StatementScope } from "@/types/api";

const PREFETCH_STALE_MS = 1000 * 60 * 60;
const DEFAULT_SCREENER_PAGE_SIZE = 50;
export const DEFAULT_STATEMENTS_PERIODS_LIMIT = 8;

export function buildDefaultScreenerPrefetchParams(opts: {
  statementScope: StatementScope;
  periodType: PeriodType;
  periodEndDate: string | null;
}) {
  const defaultFilters = parseScreenerFilters(new URLSearchParams());
  return filtersToApiQueryParams(defaultFilters, {
    statement_scope: opts.statementScope,
    period_type: opts.periodType,
    period_end_date: opts.periodEndDate,
    limit: DEFAULT_SCREENER_PAGE_SIZE,
    offset: 0,
  });
}

export function useFinintelPrefetch() {
  const queryClient = useQueryClient();
  const {
    statementScope,
    periodType,
    queryPeriodEndDate = null,
    periodView,
    snapshotId,
    cacheSnapshotKey,
  } = useAppState();
  const effectiveCacheKey = cacheSnapshotKey ?? snapshotId ?? "latest";

  const prefetchNavRoute = useCallback(
    (href: string) => {
      if (href === "/") {
        void queryClient.prefetchQuery({
          queryKey: [
            "sector-risk-summary",
            effectiveCacheKey,
            statementScope,
            periodType,
            queryPeriodEndDate ?? "latest",
          ],
          queryFn: ({ signal }) =>
            apiClient.getSectorRiskSummary(
              {
                statement_scope: statementScope,
                period_type: periodType,
                period_end_date: queryPeriodEndDate,
              },
              signal,
            ),
          staleTime: PREFETCH_STALE_MS,
        });
        return;
      }

      if (href === "/screener") {
        const params = buildDefaultScreenerPrefetchParams({
          statementScope,
          periodType,
          periodEndDate: queryPeriodEndDate,
        });
        void queryClient.prefetchQuery({
          queryKey: ["screener", effectiveCacheKey, params],
          queryFn: ({ signal }) => apiClient.getScreener(params, signal),
          staleTime: PREFETCH_STALE_MS,
        });
        return;
      }

      if (href.startsWith("/companies/")) {
        const rawTicker = href.slice("/companies/".length).split(/[/?#]/)[0] ?? "";
        const cleanTicker = decodeURIComponent(rawTicker).trim().toUpperCase();
        if (!cleanTicker) return;
        void queryClient.prefetchQuery({
          queryKey: [
            "company-profile",
            effectiveCacheKey,
            cleanTicker,
            statementScope,
            periodView,
          ],
          queryFn: ({ signal }) =>
            apiClient.getCompanyProfile(
              cleanTicker,
              { statement_scope: statementScope, period_view: periodView },
              signal,
            ),
          staleTime: PREFETCH_STALE_MS,
        });
      }
    },
    [
      effectiveCacheKey,
      periodType,
      periodView,
      queryClient,
      queryPeriodEndDate,
      statementScope,
    ],
  );

  const prefetchCompanyTab = useCallback(
    (ticker: string, tab: CompanyTab, metricName: RatioName = "roe_total") => {
      const cleanTicker = ticker.trim().toUpperCase();
      if (!cleanTicker) return;

      if (tab === "statements") {
        void queryClient.prefetchQuery({
          queryKey: [
            "company-statements",
            effectiveCacheKey,
            cleanTicker,
            "INCOME_STATEMENT",
            statementScope,
            periodType,
            DEFAULT_STATEMENTS_PERIODS_LIMIT,
          ],
          queryFn: ({ signal }) =>
            apiClient.getCompanyStatements(
              cleanTicker,
              {
                statement_type: "INCOME_STATEMENT",
                statement_scope: statementScope,
                period_type: periodType,
                periods_limit: DEFAULT_STATEMENTS_PERIODS_LIMIT,
              },
              signal,
            ),
          staleTime: PREFETCH_STALE_MS,
        });
        return;
      }

      if (tab === "ratios") {
        void queryClient.prefetchQuery({
          queryKey: [
            "company-benchmarks",
            effectiveCacheKey,
            cleanTicker,
            metricName,
            statementScope,
            periodType,
            queryPeriodEndDate ?? "latest",
          ],
          queryFn: ({ signal }) =>
            apiClient.getCompanyBenchmarks(
              cleanTicker,
              {
                metric_name: metricName,
                statement_scope: statementScope,
                period_type: periodType,
                period_end_date: queryPeriodEndDate,
                include_history: true,
                peer_limit: 200,
              },
              signal,
            ),
          staleTime: PREFETCH_STALE_MS,
        });
      }
    },
    [effectiveCacheKey, periodType, queryClient, queryPeriodEndDate, statementScope],
  );

  return { prefetchNavRoute, prefetchCompanyTab };
}
