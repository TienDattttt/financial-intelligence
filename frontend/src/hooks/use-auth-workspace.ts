"use client";

import * as React from "react";
import {
  QueryClient,
  QueryClientContext,
  useMutation,
  useQuery,
} from "@tanstack/react-query";
import { ApiError } from "@/lib/api-client";
import { authApi, workspaceApi } from "@/lib/auth-api";
import {
  getWatchlistServerSnapshot,
  getWatchlistSnapshot,
  selectWorkspaceWatchlist,
  subscribePreferences,
  toggleWatchlistTicker,
} from "@/lib/watchlist-store";

export const AUTH_SESSION_QUERY_KEY = ["auth", "session"] as const;
export const WORKSPACE_WATCHLISTS_QUERY_KEY = ["workspace", "watchlists"] as const;
export const MY_QUOTA_QUERY_KEY = ["quota", "me"] as const;

const FALLBACK_QUERY_CLIENT = new QueryClient({
  defaultOptions: { queries: { retry: false, enabled: false } },
});

export function useOptionalQueryClient(): QueryClient | undefined {
  return React.useContext(QueryClientContext);
}

export function useAuthSession() {
  const client = useOptionalQueryClient();
  return useQuery(
    {
      queryKey: AUTH_SESSION_QUERY_KEY,
      queryFn: ({ signal }) => authApi.getSessionStatus(signal),
      enabled: client !== undefined,
      retry: false,
      staleTime: 30_000,
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
}

export function useServerWatchlists(enabled: boolean) {
  const client = useOptionalQueryClient();
  return useQuery(
    {
      queryKey: WORKSPACE_WATCHLISTS_QUERY_KEY,
      queryFn: ({ signal }) => workspaceApi.listWatchlists(signal),
      enabled: enabled && client !== undefined,
      retry: false,
      staleTime: 15_000,
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
}

export function useWatchlistWorkspace() {
  const client = useOptionalQueryClient();
  const session = useAuthSession();
  const isAuthenticated = session.data?.authenticated === true;
  const isGuest = session.data?.authenticated === false || !client;
  const lists = useServerWatchlists(isAuthenticated);
  const localTickers = React.useSyncExternalStore(
    subscribePreferences,
    getWatchlistSnapshot,
    getWatchlistServerSnapshot,
  );
  const defaultWatchlist = selectWorkspaceWatchlist(lists.data?.watchlists ?? []);
  const lock = React.useRef(false);
  const handleToggleMutation = useMutation({
    mutationFn: async (ticker: string) => {
      if (!defaultWatchlist) {
        const { watchlist } = await workspaceApi.importLocalWatchlist([ticker]);
        if (!watchlist.items.includes(ticker)) throw new Error("Danh mục theo dõi đã đầy.");
      } else if (defaultWatchlist.items.includes(ticker)) {
        await workspaceApi.removeTicker(defaultWatchlist.watchlist_id, ticker);
      } else {
        await workspaceApi.addTicker(defaultWatchlist.watchlist_id, ticker);
      }
    },
    onSettled: async () => {
      try {
        await client?.invalidateQueries({ queryKey: WORKSPACE_WATCHLISTS_QUERY_KEY });
      } finally {
        lock.current = false;
      }
    },
  }, client ?? FALLBACK_QUERY_CLIENT);
  const isReady = isGuest || (isAuthenticated && lists.isSuccess);
  const { mutate, isPending } = handleToggleMutation;
  const toggleTicker = React.useCallback((ticker: string) => {
    if (!isReady || lock.current) return;
    if (isGuest) {
      toggleWatchlistTicker(ticker);
    } else {
      lock.current = true;
      mutate(ticker);
    }
  }, [isGuest, isReady, mutate]);

  return {
    defaultWatchlist,
    serverWatchlists: isAuthenticated ? lists.data?.watchlists ?? [] : [],
    tickers: isGuest ? localTickers : defaultWatchlist?.items ?? getWatchlistServerSnapshot(),
    targetName: isGuest ? "Danh sách theo dõi trên trình duyệt" : defaultWatchlist?.name ?? "Danh sách mặc định",
    isAuthenticated,
    isGuest,
    isReady,
    isPending,
    error: session.isError || (isAuthenticated && lists.isError)
      ? "Không thể tải danh sách theo dõi."
      : handleToggleMutation.error instanceof ApiError
        ? handleToggleMutation.error.message
        : handleToggleMutation.isError
          ? "Không thể cập nhật danh sách theo dõi."
          : null,
    retry: isAuthenticated ? lists.refetch : session.refetch,
    toggleTicker,
  };
}

export function useTickerAnalystNotes(ticker: string | null, enabled: boolean) {
  const client = useOptionalQueryClient();
  const cleanTicker = (ticker ?? "").trim().toUpperCase();
  return useQuery(
    {
      queryKey: ["workspace", "notes", cleanTicker],
      queryFn: ({ signal }) => workspaceApi.listNotes(cleanTicker, signal),
      enabled: enabled && client !== undefined && cleanTicker.length > 0,
      retry: false,
      staleTime: 15_000,
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
}

export function useAuthSessionsList(enabled: boolean) {
  const client = useOptionalQueryClient();
  return useQuery(
    {
      queryKey: ["auth", "sessions"],
      queryFn: ({ signal }) => authApi.getSessions(signal),
      enabled: enabled && client !== undefined,
      retry: false,
      staleTime: 15_000,
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
}

export function useMyAuditActivity(enabled: boolean) {
  const client = useOptionalQueryClient();
  return useQuery(
    {
      queryKey: ["audit", "my-activity"],
      queryFn: ({ signal }) => authApi.getMyActivity(30, 0, signal),
      enabled: enabled && client !== undefined,
      retry: false,
      staleTime: 15_000,
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
}

export function useMyQuota(enabled = true) {
  const client = useOptionalQueryClient();
  return useQuery(
    {
      queryKey: MY_QUOTA_QUERY_KEY,
      queryFn: ({ signal }) => authApi.getMyQuota(signal),
      enabled: enabled && client !== undefined,
      retry: false,
      staleTime: 15_000,
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
}

export function useInvalidateAuthAndWorkspace() {
  const queryClient = useOptionalQueryClient();
  return async () => {
    if (!queryClient) return;
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: AUTH_SESSION_QUERY_KEY }),
      queryClient.invalidateQueries({ queryKey: WORKSPACE_WATCHLISTS_QUERY_KEY }),
      queryClient.invalidateQueries({ queryKey: MY_QUOTA_QUERY_KEY }),
      queryClient.invalidateQueries({ queryKey: ["auth", "sessions"] }),
      queryClient.invalidateQueries({ queryKey: ["audit", "my-activity"] }),
    ]);
  };
}

export function useLogoutMutation() {
  const invalidateAll = useInvalidateAuthAndWorkspace();
  return useMutation({
    mutationFn: () => authApi.logout(),
    onSuccess: async () => {
      await invalidateAll();
    },
  });
}
