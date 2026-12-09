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
  clearLocalSavedScreens,
  DEFAULT_SCREENER_FILTERS,
  deleteSavedScreen as deleteLocalSavedScreen,
  getSavedScreensServerSnapshot,
  getSavedScreensSnapshot,
  renameSavedScreen as renameLocalSavedScreen,
  saveScreenerView as saveLocalScreenerView,
  ScreenerFilterStateSchema,
  subscribeSavedScreens,
  type SavedScreen,
  type ScreenerFilterState,
} from "@/lib/saved-screens-store";
import {
  getWatchlistServerSnapshot,
  getWatchlistSnapshot,
  selectWorkspaceWatchlist,
  subscribePreferences,
  toggleWatchlistTicker,
} from "@/lib/watchlist-store";

export const AUTH_SESSION_QUERY_KEY = ["auth", "session"] as const;
export const WORKSPACE_WATCHLISTS_QUERY_KEY = ["workspace", "watchlists"] as const;
export const WORKSPACE_SAVED_SCREENS_QUERY_KEY = ["workspace", "saved-screens"] as const;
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

export function useMyProfile(enabled: boolean) {
  const client = useOptionalQueryClient();
  return useQuery(
    {
      queryKey: ["auth", "me"] as const,
      queryFn: ({ signal }) => authApi.getMe(signal),
      enabled: enabled && client !== undefined,
      retry: false,
      staleTime: 15_000,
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

export function useServerSavedScreens(enabled: boolean) {
  const client = useOptionalQueryClient();
  return useQuery(
    {
      queryKey: WORKSPACE_SAVED_SCREENS_QUERY_KEY,
      queryFn: ({ signal }) => workspaceApi.listSavedScreens(signal),
      enabled: enabled && client !== undefined,
      retry: false,
      staleTime: 15_000,
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
}

export type SavedScreenMutationResult =
  | { ok: true; screen: SavedScreen }
  | { ok: false; error: string };

export function useSavedScreensWorkspace() {
  const client = useOptionalQueryClient();
  const session = useAuthSession();
  const isAuthenticated = session.data?.authenticated === true;
  const isGuest = session.data?.authenticated === false || !client;
  const serverQuery = useServerSavedScreens(isAuthenticated);
  const localScreens = React.useSyncExternalStore(
    subscribeSavedScreens,
    getSavedScreensSnapshot,
    getSavedScreensServerSnapshot,
  );
  const serverScreens = React.useMemo<SavedScreen[]>(() => {
    if (!isAuthenticated) return [];
    return (serverQuery.data?.screens ?? []).map((item) => {
      const parsed = ScreenerFilterStateSchema.safeParse({
        ...DEFAULT_SCREENER_FILTERS,
        ...(item.filters_json ?? {}),
      });
      return {
        id: item.screen_id,
        name: item.name,
        createdAt: item.created_at,
        updatedAt: item.updated_at,
        filters: parsed.success ? parsed.data : DEFAULT_SCREENER_FILTERS,
      };
    });
  }, [isAuthenticated, serverQuery.data?.screens]);

  const [pending, setPending] = React.useState(false);

  const saveScreen = React.useCallback(
    async (
      name: string,
      filters: Partial<ScreenerFilterState>,
    ): Promise<SavedScreenMutationResult> => {
      if (isGuest) {
        return saveLocalScreenerView(name, filters);
      }
      const cleanName = name.trim();
      if (!cleanName) {
        return { ok: false, error: "Vui lòng nhập tên bộ lọc cần lưu." };
      }
      if (cleanName.length > 60) {
        return { ok: false, error: "Tên bộ lọc tối đa 60 ký tự." };
      }
      const parsedFilters = ScreenerFilterStateSchema.safeParse({
        ...DEFAULT_SCREENER_FILTERS,
        ...filters,
      });
      if (!parsedFilters.success) {
        return { ok: false, error: "Tham số bộ lọc không hợp lệ." };
      }
      setPending(true);
      try {
        const created = await workspaceApi.createSavedScreen(
          cleanName,
          parsedFilters.data,
        );
        await client?.invalidateQueries({
          queryKey: WORKSPACE_SAVED_SCREENS_QUERY_KEY,
        });
        return {
          ok: true,
          screen: {
            id: created.screen_id,
            name: created.name,
            createdAt: created.created_at,
            updatedAt: created.updated_at,
            filters: parsedFilters.data,
          },
        };
      } catch (err) {
        return {
          ok: false,
          error:
            err instanceof ApiError
              ? err.message
              : "Không thể lưu bộ lọc lên tài khoản.",
        };
      } finally {
        setPending(false);
      }
    },
    [client, isGuest],
  );

  const renameScreen = React.useCallback(
    async (id: string, nextName: string): Promise<SavedScreenMutationResult> => {
      if (isGuest) {
        return renameLocalSavedScreen(id, nextName);
      }
      const cleanName = nextName.trim();
      if (!cleanName) {
        return { ok: false, error: "Tên bộ lọc không được để trống." };
      }
      if (cleanName.length > 60) {
        return { ok: false, error: "Tên bộ lọc tối đa 60 ký tự." };
      }
      const current = serverScreens.find((s) => s.id === id);
      if (!current) {
        return { ok: false, error: "Không tìm thấy bộ lọc đã lưu." };
      }
      const duplicate = serverScreens.some(
        (s) => s.id !== id && s.name.toLowerCase() === cleanName.toLowerCase(),
      );
      if (duplicate) {
        return { ok: false, error: "Đã tồn tại bộ lọc khác cùng tên này." };
      }
      setPending(true);
      try {
        let created;
        try {
          created = await workspaceApi.createSavedScreen(
            cleanName,
            current.filters,
          );
          if (created.screen_id !== id) {
            await workspaceApi.deleteSavedScreen(id);
          }
        } catch (firstErr) {
          if (!(firstErr instanceof ApiError && firstErr.status === 403)) {
            throw firstErr;
          }
          await workspaceApi.deleteSavedScreen(id);
          try {
            created = await workspaceApi.createSavedScreen(
              cleanName,
              current.filters,
            );
          } catch (secondErr) {
            try {
              await workspaceApi.createSavedScreen(
                current.name,
                current.filters,
              );
            } catch {
              // Best-effort rollback
            }
            await client?.invalidateQueries({
              queryKey: WORKSPACE_SAVED_SCREENS_QUERY_KEY,
            });
            throw secondErr;
          }
        }
        await client?.invalidateQueries({
          queryKey: WORKSPACE_SAVED_SCREENS_QUERY_KEY,
        });
        return {
          ok: true,
          screen: {
            id: created.screen_id,
            name: created.name,
            createdAt: created.created_at,
            updatedAt: created.updated_at,
            filters: current.filters,
          },
        };
      } catch (err) {
        return {
          ok: false,
          error:
            err instanceof ApiError
              ? err.message
              : "Không thể đổi tên bộ lọc trên tài khoản.",
        };
      } finally {
        setPending(false);
      }
    },
    [client, isGuest, serverScreens],
  );

  const deleteScreen = React.useCallback(
    async (id: string): Promise<void> => {
      if (isGuest) {
        deleteLocalSavedScreen(id);
        return;
      }
      setPending(true);
      try {
        await workspaceApi.deleteSavedScreen(id);
        await client?.invalidateQueries({
          queryKey: WORKSPACE_SAVED_SCREENS_QUERY_KEY,
        });
      } finally {
        setPending(false);
      }
    },
    [client, isGuest],
  );

  const pendingLocalScreens = React.useMemo<readonly SavedScreen[]>(() => {
    if (!isAuthenticated || localScreens.length === 0) return [];
    const serverNames = new Set(
      serverScreens.map((s) => s.name.trim().toLowerCase()),
    );
    return localScreens.filter(
      (s) => !serverNames.has(s.name.trim().toLowerCase()),
    );
  }, [isAuthenticated, localScreens, serverScreens]);

  const syncLocalScreens = React.useCallback(async (): Promise<{
    synced: number;
    error: string | null;
  }> => {
    if (!isAuthenticated || localScreens.length === 0) {
      return { synced: 0, error: null };
    }
    setPending(true);
    let synced = 0;
    try {
      for (const scr of pendingLocalScreens) {
        await workspaceApi.createSavedScreen(scr.name, scr.filters);
        synced += 1;
      }
      clearLocalSavedScreens();
      await client?.invalidateQueries({
        queryKey: WORKSPACE_SAVED_SCREENS_QUERY_KEY,
      });
      return { synced, error: null };
    } catch (err) {
      await client?.invalidateQueries({
        queryKey: WORKSPACE_SAVED_SCREENS_QUERY_KEY,
      });
      return {
        synced,
        error:
          err instanceof ApiError
            ? err.message
            : "Không thể đồng bộ bộ lọc từ trình duyệt.",
      };
    } finally {
      setPending(false);
    }
  }, [client, isAuthenticated, localScreens.length, pendingLocalScreens]);

  return {
    screens: isGuest ? localScreens : serverScreens,
    pendingLocalScreens,
    isAuthenticated,
    isGuest,
    isReady: isGuest || (isAuthenticated && serverQuery.isSuccess),
    isPending: pending || serverQuery.isFetching,
    error:
      isAuthenticated && serverQuery.isError
        ? "Không thể tải bộ lọc đã lưu."
        : null,
    saveScreen,
    renameScreen,
    deleteScreen,
    syncLocalScreens,
  };
}

// TanStack Query v5 prefix matching for complete auth/workspace cache isolation.
// Source: https://tanstack.com/query/v5/docs/reference/QueryClient#queryclientremovequeries
export const PRIVATE_AUTH_QUERY_PREFIXES: readonly (readonly string[])[] = [
  ["auth", "me"],
  WORKSPACE_WATCHLISTS_QUERY_KEY,
  WORKSPACE_SAVED_SCREENS_QUERY_KEY,
  MY_QUOTA_QUERY_KEY,
  ["auth", "sessions"],
  ["audit", "my-activity"],
  ["alerts"],
  ["forensic-agent"],
  ["workspace"],
  ["b2b"],
  ["ops-qa-queue"],
  ["ops-issuer-lifecycle"],
  ["ops-audit-logs"],
  ["hitl-summary"],
  ["private-credit-dossiers"],
];

export function useClearAuthSessionAndWorkspace() {
  const queryClient = useOptionalQueryClient();
  return async () => {
    if (!queryClient) return;
    queryClient.setQueryData(AUTH_SESSION_QUERY_KEY, (prev: unknown) => {
      const configured =
        typeof prev === "object" &&
        prev !== null &&
        "auth_configured" in prev &&
        typeof (prev as { auth_configured?: unknown }).auth_configured === "boolean"
          ? (prev as { auth_configured: boolean }).auth_configured
          : true;
      return {
        authenticated: false,
        auth_configured: configured,
        user: null,
      };
    });
    await Promise.all(
      PRIVATE_AUTH_QUERY_PREFIXES.map((queryKey) =>
        queryClient.cancelQueries({ queryKey }),
      ),
    );
    for (const queryKey of PRIVATE_AUTH_QUERY_PREFIXES) {
      queryClient.removeQueries({ queryKey });
    }
  };
}

export function useInvalidateAuthAndWorkspace() {
  const queryClient = useOptionalQueryClient();
  return async () => {
    if (!queryClient) return;
    queryClient.removeQueries({ queryKey: ["forensic-agent"] });
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: AUTH_SESSION_QUERY_KEY }),
      ...PRIVATE_AUTH_QUERY_PREFIXES.map((queryKey) =>
        queryClient.invalidateQueries({ queryKey }),
      ),
    ]);
  };
}

export function useLogoutMutation() {
  const client = useOptionalQueryClient();
  const clearAuth = useClearAuthSessionAndWorkspace();
  return useMutation(
    {
      mutationFn: () => authApi.logout(),
      onSuccess: async () => {
        await clearAuth();
      },
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
}
