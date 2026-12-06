import { useQuery } from "@tanstack/react-query";

import { apiRequest } from "@/api/client";
import type { components } from "@/types/api.generated";

type Schemas = components["schemas"];

export type MetaPeriodsResponse = Schemas["MetaPeriodsResponse"];
export type IssuersPageResponse = Schemas["IssuersPageResponse"];
export type IssuerItem = Schemas["IssuerItem"];
export type DataFreshnessItem = Schemas["DataFreshnessItem"];

export const ISSUER_SEARCH_LIMIT = 20;

export function buildIssuerSearchPath(query: string): string {
  const trimmed = query.trim();
  if (!trimmed) {
    return `/api/v1/issuers?limit=${ISSUER_SEARCH_LIMIT}`;
  }
  return `/api/v1/issuers?q=${encodeURIComponent(trimmed)}&limit=${ISSUER_SEARCH_LIMIT}`;
}

export async function fetchMetaPeriods(
  signal?: AbortSignal,
): Promise<MetaPeriodsResponse> {
  return apiRequest<MetaPeriodsResponse>(
    "/api/v2/meta/periods",
    { signal },
    { skipSnapshotPin: true },
  );
}

export async function fetchIssuerSearch(
  query: string,
  signal?: AbortSignal,
): Promise<IssuersPageResponse> {
  return apiRequest<IssuersPageResponse>(buildIssuerSearchPath(query), {
    signal,
  });
}

export function useMetaPeriodsQuery(options?: { readonly enabled?: boolean }) {
  return useQuery<MetaPeriodsResponse>({
    queryKey: ["meta", "periods"],
    queryFn: ({ signal }) => fetchMetaPeriods(signal),
    staleTime: 5 * 60_000,
    enabled: options?.enabled ?? true,
  });
}

export function useIssuerSearchQuery(
  query: string,
  options?: { readonly enabled?: boolean },
) {
  const trimmed = query.trim();
  return useQuery<IssuersPageResponse>({
    queryKey: ["issuers", "search", trimmed, ISSUER_SEARCH_LIMIT],
    queryFn: ({ signal }) => fetchIssuerSearch(trimmed, signal),
    staleTime: 60_000,
    enabled: options?.enabled ?? true,
  });
}
