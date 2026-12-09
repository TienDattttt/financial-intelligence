"use client";

import { QueryClient, useMutation, useQuery } from "@tanstack/react-query";
import type { CompanyTab } from "@/components/company/CompanyHeader";
import { useOptionalQueryClient } from "@/hooks/use-auth-workspace";
import { workspaceApi } from "@/lib/auth-api";
import type {
  WorkspaceHandoffResponse,
  WorkspaceHandoffUpdateRequest,
} from "@/types/api";

export const WORKSPACE_HANDOFF_QUERY_KEY = ["workspace", "handoff"] as const;
export const HANDOFF_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

const VALID_WEB_COMPANY_TABS: readonly CompanyTab[] = [
  "overview",
  "statements",
  "ratios",
  "quality",
  "model",
  "lineage",
];

const FALLBACK_HANDOFF_CLIENT = new QueryClient({
  defaultOptions: { queries: { retry: false, enabled: false } },
});

export function parseWebCompanyTab(raw: string | null | undefined): CompanyTab {
  const normalized = (raw ?? "").trim().toLowerCase();
  if (!normalized) return "overview";
  if (normalized === "filings") return "lineage";
  if (normalized === "risk") return "model";
  if ((VALID_WEB_COMPANY_TABS as readonly string[]).includes(normalized)) {
    return normalized as CompanyTab;
  }
  return "overview";
}

export function isHandoffFreshFromMobile(
  handoff: WorkspaceHandoffResponse | null | undefined,
  nowMs: number = Date.now(),
): handoff is WorkspaceHandoffResponse {
  if (!handoff || handoff.source_device !== "mobile") {
    return false;
  }
  const updatedMs = Date.parse(handoff.updated_at);
  if (!Number.isFinite(updatedMs)) {
    return false;
  }
  const ageMs = nowMs - updatedMs;
  if (ageMs > HANDOFF_MAX_AGE_MS) {
    return false;
  }
  const hasTicker = Boolean(handoff.ticker && handoff.ticker.trim().length > 0);
  const cleanRoute = (handoff.route ?? "").trim();
  const hasNonRootRoute = cleanRoute.length > 0 && cleanRoute !== "/";
  return hasTicker || hasNonRootRoute;
}

export function resolveSafeWebHandoffHref(
  handoff: WorkspaceHandoffResponse,
): string {
  const cleanTicker = (handoff.ticker ?? "").trim().toUpperCase();
  if (cleanTicker && /^[A-Z0-9]{1,10}$/.test(cleanTicker)) {
    const base = `/companies/${encodeURIComponent(cleanTicker)}`;
    if (handoff.tab && handoff.tab.trim().length > 0) {
      const mappedTab = parseWebCompanyTab(handoff.tab);
      return `${base}?tab=${encodeURIComponent(mappedTab)}`;
    }
    return base;
  }

  const rawRoute = (handoff.route ?? "").trim();
  if (
    !rawRoute.startsWith("/") ||
    rawRoute.startsWith("//") ||
    rawRoute.includes("://") ||
    rawRoute.includes("\\") ||
    /[\u0000-\u001f]/.test(rawRoute)
  ) {
    return "/";
  }
  return rawRoute;
}

export function useWorkspaceHandoff(enabled: boolean) {
  const client = useOptionalQueryClient();
  return useQuery(
    {
      queryKey: WORKSPACE_HANDOFF_QUERY_KEY,
      queryFn: ({ signal }) => workspaceApi.getHandoff(signal),
      enabled: enabled && client !== undefined,
      retry: false,
      staleTime: 15_000,
    },
    client ?? FALLBACK_HANDOFF_CLIENT,
  );
}

export function usePutWorkspaceHandoffMutation() {
  const client = useOptionalQueryClient();
  return useMutation(
    {
      mutationFn: (payload: WorkspaceHandoffUpdateRequest) =>
        workspaceApi.putHandoff(payload),
      onSuccess: (data) => {
        client?.setQueryData(WORKSPACE_HANDOFF_QUERY_KEY, data);
      },
    },
    client ?? FALLBACK_HANDOFF_CLIENT,
  );
}

export function useDismissMobileHandoffMutation() {
  const client = useOptionalQueryClient();
  return useMutation(
    {
      mutationFn: () =>
        workspaceApi.putHandoff({
          route: "/",
          ticker: null,
          tab: null,
          period: null,
          scope: null,
          source_device: "web",
        }),
      onSuccess: (data) => {
        client?.setQueryData(WORKSPACE_HANDOFF_QUERY_KEY, data);
      },
    },
    client ?? FALLBACK_HANDOFF_CLIENT,
  );
}
