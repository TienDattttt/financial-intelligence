import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import { apiRequest } from "@/api/client";
import { V3_NUMERIC_ROUTE_PARAM_KEYS } from "@/api/queries/screener";
import { useSession } from "@/auth/session-provider";
import { normalizeGuestTicker, normalizeGuestTickerList } from "@/cache/guest-watchlist-core";
import type { components } from "@/types/api.generated";

type Schemas = components["schemas"];

export type WatchlistResponseItem = Schemas["WatchlistResponseItem"];
export type WatchlistLimitsInfo = Schemas["WatchlistLimitsInfo"];
export type WatchlistsListResponse = Schemas["WatchlistsListResponse"];
export type WatchlistCreateRequest = Schemas["WatchlistCreateRequest"];
export type WatchlistRenameRequest = Schemas["WatchlistRenameRequest"];
export type ImportLocalWatchlistRequest = Schemas["ImportLocalWatchlistRequest"];
export type ImportLocalWatchlistResponse = Schemas["ImportLocalWatchlistResponse"];
export type WorkspaceDeleteResponse = Schemas["WorkspaceDeleteResponse"];

export type AnalystNoteItem = Schemas["AnalystNoteItem"];
export type AnalystNotesListResponse = Schemas["AnalystNotesListResponse"];
export type AnalystNoteCreateRequest = Schemas["AnalystNoteCreateRequest"];
export type AnalystNoteUpdateRequest = Schemas["AnalystNoteUpdateRequest"];

export type SavedScreenItem = Schemas["SavedScreenItem"];
export type SavedScreensListResponse = Schemas["SavedScreensListResponse"];
export type SavedScreenCreateRequest = Schemas["SavedScreenCreateRequest"];

export const WATCHLISTS_QUERY_KEY = ["workspace", "watchlists"] as const;
export const SAVED_SCREENS_QUERY_KEY = ["workspace", "saved-screens"] as const;

export function buildNotesQueryKey(ticker: string) {
  const normalized = normalizeWatchlistTicker(ticker) ?? ticker.trim().toUpperCase();
  return ["workspace", "notes", normalized] as const;
}

export function normalizeWatchlistTicker(raw: string | null | undefined): string | null {
  return normalizeGuestTicker(raw);
}

export async function fetchWatchlists(
  signal?: AbortSignal,
): Promise<WatchlistsListResponse> {
  return apiRequest<WatchlistsListResponse>(
    "/api/v3/workspace/watchlists",
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function createWatchlist(
  payload: WatchlistCreateRequest,
): Promise<WatchlistResponseItem> {
  return apiRequest<WatchlistResponseItem>(
    "/api/v3/workspace/watchlists",
    {
      method: "POST",
      body: JSON.stringify({ name: payload.name.trim() }),
    },
    { skipSnapshotPin: true },
  );
}

export async function renameWatchlist(
  watchlistId: string,
  payload: WatchlistRenameRequest,
): Promise<WatchlistResponseItem> {
  return apiRequest<WatchlistResponseItem>(
    `/api/v3/workspace/watchlists/${encodeURIComponent(watchlistId)}`,
    {
      method: "PATCH",
      body: JSON.stringify({ name: payload.name.trim() }),
    },
    { skipSnapshotPin: true },
  );
}

export async function deleteWatchlist(
  watchlistId: string,
): Promise<WorkspaceDeleteResponse> {
  return apiRequest<WorkspaceDeleteResponse>(
    `/api/v3/workspace/watchlists/${encodeURIComponent(watchlistId)}`,
    { method: "DELETE" },
    { skipSnapshotPin: true },
  );
}

export async function addWatchlistTicker(
  watchlistId: string,
  ticker: string,
): Promise<WatchlistResponseItem> {
  const normalized = normalizeWatchlistTicker(ticker);
  if (!normalized) {
    throw new Error("Mã chứng khoán không hợp lệ.");
  }
  return apiRequest<WatchlistResponseItem>(
    `/api/v3/workspace/watchlists/${encodeURIComponent(watchlistId)}/items/${encodeURIComponent(normalized)}`,
    { method: "PUT" },
    { skipSnapshotPin: true },
  );
}

export async function removeWatchlistTicker(
  watchlistId: string,
  ticker: string,
): Promise<WorkspaceDeleteResponse> {
  const normalized = normalizeWatchlistTicker(ticker) ?? ticker.trim().toUpperCase();
  return apiRequest<WorkspaceDeleteResponse>(
    `/api/v3/workspace/watchlists/${encodeURIComponent(watchlistId)}/items/${encodeURIComponent(normalized)}`,
    { method: "DELETE" },
    { skipSnapshotPin: true },
  );
}

export async function importLocalWatchlist(
  rawTickers: readonly string[],
): Promise<ImportLocalWatchlistResponse> {
  const tickers = normalizeGuestTickerList(rawTickers);
  return apiRequest<ImportLocalWatchlistResponse>(
    "/api/v3/workspace/watchlists/import-local",
    {
      method: "POST",
      body: JSON.stringify({ tickers }),
    },
    { skipSnapshotPin: true },
  );
}

export async function fetchNotes(
  ticker: string,
  signal?: AbortSignal,
): Promise<AnalystNotesListResponse> {
  const normalized = normalizeWatchlistTicker(ticker) ?? ticker.trim().toUpperCase();
  return apiRequest<AnalystNotesListResponse>(
    `/api/v3/workspace/notes/${encodeURIComponent(normalized)}`,
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function createNote(
  ticker: string,
  payload: AnalystNoteCreateRequest,
): Promise<AnalystNoteItem> {
  const normalized = normalizeWatchlistTicker(ticker);
  if (!normalized) {
    throw new Error("Mã chứng khoán không hợp lệ.");
  }
  return apiRequest<AnalystNoteItem>(
    `/api/v3/workspace/notes/${encodeURIComponent(normalized)}`,
    {
      method: "POST",
      body: JSON.stringify({
        title: payload.title.trim(),
        content: payload.content.trim(),
        period_end_date: payload.period_end_date ?? null,
      }),
    },
    { skipSnapshotPin: true },
  );
}

export async function updateNote(
  ticker: string,
  noteId: string,
  payload: AnalystNoteUpdateRequest,
): Promise<AnalystNoteItem> {
  const normalized = normalizeWatchlistTicker(ticker) ?? ticker.trim().toUpperCase();
  return apiRequest<AnalystNoteItem>(
    `/api/v3/workspace/notes/${encodeURIComponent(normalized)}/${encodeURIComponent(noteId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
    { skipSnapshotPin: true },
  );
}

export async function deleteNote(
  ticker: string,
  noteId: string,
): Promise<WorkspaceDeleteResponse> {
  const normalized = normalizeWatchlistTicker(ticker) ?? ticker.trim().toUpperCase();
  return apiRequest<WorkspaceDeleteResponse>(
    `/api/v3/workspace/notes/${encodeURIComponent(normalized)}/${encodeURIComponent(noteId)}`,
    { method: "DELETE" },
    { skipSnapshotPin: true },
  );
}

export async function fetchSavedScreens(
  signal?: AbortSignal,
): Promise<SavedScreensListResponse> {
  return apiRequest<SavedScreensListResponse>(
    "/api/v3/workspace/saved-screens",
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function createSavedScreen(
  payload: SavedScreenCreateRequest,
): Promise<SavedScreenItem> {
  return apiRequest<SavedScreenItem>(
    "/api/v3/workspace/saved-screens",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    { skipSnapshotPin: true },
  );
}

export async function deleteSavedScreen(
  screenId: string,
): Promise<WorkspaceDeleteResponse> {
  return apiRequest<WorkspaceDeleteResponse>(
    `/api/v3/workspace/saved-screens/${encodeURIComponent(screenId)}`,
    { method: "DELETE" },
    { skipSnapshotPin: true },
  );
}

export function useWatchlistsQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<WatchlistsListResponse> {
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";

  return useQuery<WatchlistsListResponse>({
    queryKey: WATCHLISTS_QUERY_KEY,
    queryFn: ({ signal }) => fetchWatchlists(signal),
    staleTime: 30_000,
    enabled: isAuthenticated && (options?.enabled ?? true),
  });
}

export function useCreateWatchlistMutation(): UseMutationResult<
  WatchlistResponseItem,
  Error,
  WatchlistCreateRequest
> {
  const queryClient = useQueryClient();
  return useMutation<WatchlistResponseItem, Error, WatchlistCreateRequest>({
    mutationFn: createWatchlist,
    onSuccess: (created) => {
      queryClient.setQueryData<WatchlistsListResponse>(WATCHLISTS_QUERY_KEY, (prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          watchlists: [...prev.watchlists, created],
        };
      });
      void queryClient.invalidateQueries({ queryKey: WATCHLISTS_QUERY_KEY });
    },
  });
}

export function useRenameWatchlistMutation(): UseMutationResult<
  WatchlistResponseItem,
  Error,
  { readonly watchlistId: string; readonly name: string }
> {
  const queryClient = useQueryClient();
  return useMutation<
    WatchlistResponseItem,
    Error,
    { readonly watchlistId: string; readonly name: string }
  >({
    mutationFn: ({ watchlistId, name }) => renameWatchlist(watchlistId, { name }),
    onSuccess: (updated) => {
      queryClient.setQueryData<WatchlistsListResponse>(WATCHLISTS_QUERY_KEY, (prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          watchlists: prev.watchlists.map((item) =>
            item.watchlist_id === updated.watchlist_id ? updated : item,
          ),
        };
      });
      void queryClient.invalidateQueries({ queryKey: WATCHLISTS_QUERY_KEY });
    },
  });
}

export function useDeleteWatchlistMutation(): UseMutationResult<
  WorkspaceDeleteResponse,
  Error,
  string
> {
  const queryClient = useQueryClient();
  return useMutation<WorkspaceDeleteResponse, Error, string>({
    mutationFn: deleteWatchlist,
    onSuccess: (_res, watchlistId) => {
      queryClient.setQueryData<WatchlistsListResponse>(WATCHLISTS_QUERY_KEY, (prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          watchlists: prev.watchlists.filter((item) => item.watchlist_id !== watchlistId),
        };
      });
      void queryClient.invalidateQueries({ queryKey: WATCHLISTS_QUERY_KEY });
    },
  });
}

export function useAddWatchlistTickerMutation(): UseMutationResult<
  WatchlistResponseItem,
  Error,
  { readonly watchlistId: string; readonly ticker: string }
> {
  const queryClient = useQueryClient();
  return useMutation<
    WatchlistResponseItem,
    Error,
    { readonly watchlistId: string; readonly ticker: string }
  >({
    mutationFn: ({ watchlistId, ticker }) => addWatchlistTicker(watchlistId, ticker),
    onSuccess: (updated) => {
      queryClient.setQueryData<WatchlistsListResponse>(WATCHLISTS_QUERY_KEY, (prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          watchlists: prev.watchlists.map((item) =>
            item.watchlist_id === updated.watchlist_id ? updated : item,
          ),
        };
      });
      void queryClient.invalidateQueries({ queryKey: WATCHLISTS_QUERY_KEY });
    },
  });
}

export function useRemoveWatchlistTickerMutation(): UseMutationResult<
  WorkspaceDeleteResponse,
  Error,
  { readonly watchlistId: string; readonly ticker: string }
> {
  const queryClient = useQueryClient();
  return useMutation<
    WorkspaceDeleteResponse,
    Error,
    { readonly watchlistId: string; readonly ticker: string }
  >({
    mutationFn: ({ watchlistId, ticker }) => removeWatchlistTicker(watchlistId, ticker),
    onSuccess: (_res, { watchlistId, ticker }) => {
      const normalized = normalizeWatchlistTicker(ticker) ?? ticker.trim().toUpperCase();
      queryClient.setQueryData<WatchlistsListResponse>(WATCHLISTS_QUERY_KEY, (prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          watchlists: prev.watchlists.map((item) =>
            item.watchlist_id === watchlistId
              ? { ...item, items: item.items.filter((t) => t !== normalized) }
              : item,
          ),
        };
      });
      void queryClient.invalidateQueries({ queryKey: WATCHLISTS_QUERY_KEY });
    },
  });
}

export function useImportLocalWatchlistMutation(): UseMutationResult<
  ImportLocalWatchlistResponse,
  Error,
  { readonly tickers: readonly string[] }
> {
  const queryClient = useQueryClient();
  return useMutation<
    ImportLocalWatchlistResponse,
    Error,
    { readonly tickers: readonly string[] }
  >({
    mutationFn: ({ tickers }) => importLocalWatchlist(tickers),
    onSuccess: (res) => {
      queryClient.setQueryData<WatchlistsListResponse>(WATCHLISTS_QUERY_KEY, (prev) => {
        if (!prev) return prev;
        const exists = prev.watchlists.some(
          (item) => item.watchlist_id === res.watchlist.watchlist_id,
        );
        return {
          ...prev,
          watchlists: exists
            ? prev.watchlists.map((item) =>
                item.watchlist_id === res.watchlist.watchlist_id ? res.watchlist : item,
              )
            : [...prev.watchlists, res.watchlist],
        };
      });
      void queryClient.invalidateQueries({ queryKey: WATCHLISTS_QUERY_KEY });
    },
  });
}

export function useNotesQuery(
  ticker: string | null | undefined,
  options?: { readonly enabled?: boolean },
): UseQueryResult<AnalystNotesListResponse> {
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";
  const normalized = normalizeWatchlistTicker(ticker);

  return useQuery<AnalystNotesListResponse>({
    queryKey: buildNotesQueryKey(normalized ?? "__empty__"),
    queryFn: ({ signal }) => fetchNotes(normalized!, signal),
    staleTime: 30_000,
    enabled: isAuthenticated && Boolean(normalized) && (options?.enabled ?? true),
  });
}

export function useCreateNoteMutation(): UseMutationResult<
  AnalystNoteItem,
  Error,
  { readonly ticker: string; readonly payload: AnalystNoteCreateRequest }
> {
  const queryClient = useQueryClient();
  return useMutation<
    AnalystNoteItem,
    Error,
    { readonly ticker: string; readonly payload: AnalystNoteCreateRequest }
  >({
    mutationFn: ({ ticker, payload }) => createNote(ticker, payload),
    onSuccess: (created, { ticker }) => {
      const key = buildNotesQueryKey(ticker);
      queryClient.setQueryData<AnalystNotesListResponse>(key, (prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          notes: [created, ...prev.notes],
        };
      });
      void queryClient.invalidateQueries({ queryKey: key });
    },
  });
}

export function useUpdateNoteMutation(): UseMutationResult<
  AnalystNoteItem,
  Error,
  {
    readonly ticker: string;
    readonly noteId: string;
    readonly payload: AnalystNoteUpdateRequest;
  }
> {
  const queryClient = useQueryClient();
  return useMutation<
    AnalystNoteItem,
    Error,
    {
      readonly ticker: string;
      readonly noteId: string;
      readonly payload: AnalystNoteUpdateRequest;
    }
  >({
    mutationFn: ({ ticker, noteId, payload }) => updateNote(ticker, noteId, payload),
    onSuccess: (updated, { ticker }) => {
      const key = buildNotesQueryKey(ticker);
      queryClient.setQueryData<AnalystNotesListResponse>(key, (prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          notes: prev.notes.map((n) => (n.note_id === updated.note_id ? updated : n)),
        };
      });
      void queryClient.invalidateQueries({ queryKey: key });
    },
  });
}

export function useDeleteNoteMutation(): UseMutationResult<
  WorkspaceDeleteResponse,
  Error,
  { readonly ticker: string; readonly noteId: string }
> {
  const queryClient = useQueryClient();
  return useMutation<
    WorkspaceDeleteResponse,
    Error,
    { readonly ticker: string; readonly noteId: string }
  >({
    mutationFn: ({ ticker, noteId }) => deleteNote(ticker, noteId),
    onSuccess: (_res, { ticker, noteId }) => {
      const key = buildNotesQueryKey(ticker);
      queryClient.setQueryData<AnalystNotesListResponse>(key, (prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          notes: prev.notes.filter((n) => n.note_id !== noteId),
        };
      });
      void queryClient.invalidateQueries({ queryKey: key });
    },
  });
}

export function useSavedScreensQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<SavedScreensListResponse> {
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";

  return useQuery<SavedScreensListResponse>({
    queryKey: SAVED_SCREENS_QUERY_KEY,
    queryFn: ({ signal }) => fetchSavedScreens(signal),
    staleTime: 30_000,
    enabled: isAuthenticated && (options?.enabled ?? true),
  });
}

export function useCreateSavedScreenMutation(): UseMutationResult<
  SavedScreenItem,
  Error,
  SavedScreenCreateRequest
> {
  const queryClient = useQueryClient();
  return useMutation<SavedScreenItem, Error, SavedScreenCreateRequest>({
    mutationFn: createSavedScreen,
    onSuccess: (created) => {
      queryClient.setQueryData<SavedScreensListResponse>(SAVED_SCREENS_QUERY_KEY, (prev) => {
        if (!prev) return prev;
        return {
          screens: [created, ...prev.screens],
        };
      });
      void queryClient.invalidateQueries({ queryKey: SAVED_SCREENS_QUERY_KEY });
    },
  });
}

export function useDeleteSavedScreenMutation(): UseMutationResult<
  WorkspaceDeleteResponse,
  Error,
  string
> {
  const queryClient = useQueryClient();
  return useMutation<WorkspaceDeleteResponse, Error, string>({
    mutationFn: deleteSavedScreen,
    onSuccess: (_res, screenId) => {
      queryClient.setQueryData<SavedScreensListResponse>(SAVED_SCREENS_QUERY_KEY, (prev) => {
        if (!prev) return prev;
        return {
          screens: prev.screens.filter((s) => s.screen_id !== screenId),
        };
      });
      void queryClient.invalidateQueries({ queryKey: SAVED_SCREENS_QUERY_KEY });
    },
  });
}

function readStringFilter(
  filters: Record<string, unknown>,
  keys: readonly string[],
): string | null {
  for (const key of keys) {
    const val = filters[key];
    if (typeof val === "string" && val.trim().length > 0) {
      return val.trim();
    }
  }
  return null;
}

function readScalarFilter(
  filters: Record<string, unknown>,
  keys: readonly string[],
): string | null {
  for (const key of keys) {
    const val = filters[key];
    if (typeof val === "number" && Number.isFinite(val)) {
      return String(val);
    }
    if (typeof val === "boolean") {
      return val ? "true" : "false";
    }
    if (typeof val === "string" && val.trim().length > 0) {
      return val.trim();
    }
  }
  return null;
}

export function buildScreenerHrefFromSavedScreen(screen: SavedScreenItem): string {
  const filters = screen.filters_json ?? {};
  const params = new URLSearchParams();

  const sector = readStringFilter(filters, ["icb_code_level2", "sector", "icbCodeLevel2"]);
  if (sector) params.set("sector", sector);

  const exchange = readStringFilter(filters, ["exchange"]);
  if (exchange) params.set("exchange", exchange);

  const q = readStringFilter(filters, ["q"]);
  if (q) params.set("q", q);

  const altmanZone = readStringFilter(filters, ["altman_zone", "altmanZone"]);
  if (altmanZone) params.set("altman_zone", altmanZone);

  const beneishFlag = readStringFilter(filters, ["beneish_flag", "beneishFlag"]);
  if (beneishFlag) params.set("beneish_flag", beneishFlag);

  const minFScore = readScalarFilter(filters, ["min_f_score", "minFScore"]);
  if (minFScore !== null) params.set("min_f_score", minFScore);

  const rawTiers = filters.risk_tiers ?? filters.riskTiers;
  if (Array.isArray(rawTiers) && rawTiers.length > 0) {
    const cleaned = rawTiers
      .map((t) => (typeof t === "string" ? t.trim().toUpperCase() : ""))
      .filter(Boolean);
    if (cleaned.length > 0) {
      params.set("risk_tiers", cleaned.join(","));
    }
  } else {
    const singleTier = readStringFilter(filters, ["risk_tier", "riskTier"]);
    if (singleTier) {
      params.set("risk_tiers", singleTier.toUpperCase());
    }
  }

  const minDistressProb = readScalarFilter(filters, ["min_distress_prob", "minDistressProb"]);
  if (minDistressProb !== null) params.set("min_distress_prob", minDistressProb);

  const maxDistressProb = readScalarFilter(filters, ["max_distress_prob", "maxDistressProb"]);
  if (maxDistressProb !== null) params.set("max_distress_prob", maxDistressProb);

  const minRedFlags = readScalarFilter(filters, ["min_red_flags", "minRedFlags"]);
  if (minRedFlags !== null) params.set("min_red_flags", minRedFlags);

  const maxRedFlags = readScalarFilter(filters, ["max_red_flags", "maxRedFlags"]);
  if (maxRedFlags !== null) params.set("max_red_flags", maxRedFlags);

  const anomalyFlag = readScalarFilter(filters, ["anomaly_flag", "anomalyFlag"]);
  if (anomalyFlag !== null) params.set("anomaly_flag", anomalyFlag);

  const clusterId = readScalarFilter(filters, ["cluster_id", "clusterId"]);
  if (clusterId !== null) params.set("cluster_id", clusterId);

  for (const key of V3_NUMERIC_ROUTE_PARAM_KEYS) {
    const val = readScalarFilter(filters, [key]);
    if (val !== null) {
      params.set(key, val);
    }
  }

  const sortBy = readStringFilter(filters, ["sort_by", "sortBy"]);
  if (sortBy) params.set("sort_by", sortBy);

  const sortDir = readStringFilter(filters, ["sort_dir", "sortDir"]);
  if (sortDir) params.set("sort_dir", sortDir);

  const qs = params.toString();
  return qs ? `/(tabs)/screener?${qs}` : "/(tabs)/screener";
}

const ALTMAN_ZONE_LABELS_VI: Readonly<Record<string, string>> = {
  SAFE_ZONE: "Altman: An toàn",
  GREY_ZONE: "Altman: Vùng xám",
  DISTRESS_ZONE: "Altman: Nguy cơ",
};

const BENEISH_SAVED_LABELS_VI: Readonly<Record<string, string>> = {
  VALID: "Beneish: Hợp lệ",
  HIGH_MANIPULATION_RISK_SCREEN: "Beneish: Nghi vấn LN",
  MIXED_TAXONOMY: "Beneish: Giao thời chuẩn mực",
};

export function summarizeSavedScreenFilters(
  filters: Record<string, unknown>,
): string[] {
  const chips: string[] = [];
  const sector = readStringFilter(filters, ["icb_code_level2", "sector", "icbCodeLevel2"]);
  if (sector) chips.push(`Ngành ${sector}`);

  const exchange = readStringFilter(filters, ["exchange"]);
  if (exchange) chips.push(exchange.toUpperCase());

  const rawTiers = filters.risk_tiers ?? filters.riskTiers;
  if (Array.isArray(rawTiers) && rawTiers.length > 0) {
    const joined = rawTiers
      .map((t) => (typeof t === "string" ? t.trim().toUpperCase() : ""))
      .filter(Boolean)
      .join(", ");
    if (joined) chips.push(`Nhóm ${joined}`);
  } else {
    const singleTier = readStringFilter(filters, ["risk_tier", "riskTier"]);
    if (singleTier) chips.push(`Nhóm ${singleTier.toUpperCase()}`);
  }

  const altmanZone = readStringFilter(filters, ["altman_zone", "altmanZone"]);
  if (altmanZone) {
    const normalizedZone = altmanZone.toUpperCase();
    chips.push(ALTMAN_ZONE_LABELS_VI[normalizedZone] ?? altmanZone);
  }

  const beneishFlag = readStringFilter(filters, ["beneish_flag", "beneishFlag"]);
  if (beneishFlag) {
    const normalizedFlag = beneishFlag.toUpperCase();
    chips.push(BENEISH_SAVED_LABELS_VI[normalizedFlag] ?? beneishFlag);
  }

  const minFScore = readScalarFilter(filters, ["min_f_score", "minFScore"]);
  if (minFScore !== null) {
    chips.push(`F-Score ≥ ${minFScore}`);
  }

  const minRedFlags = readScalarFilter(filters, ["min_red_flags", "minRedFlags"]);
  const maxRedFlags = readScalarFilter(filters, ["max_red_flags", "maxRedFlags"]);
  if (minRedFlags !== null || maxRedFlags !== null) {
    chips.push(
      minRedFlags !== null && maxRedFlags !== null
        ? `Cờ đỏ ${minRedFlags}–${maxRedFlags}`
        : minRedFlags !== null
          ? `Cờ đỏ ≥ ${minRedFlags}`
          : `Cờ đỏ ≤ ${maxRedFlags}`,
    );
  }

  const anomalyFlag = readScalarFilter(filters, ["anomaly_flag", "anomalyFlag"]);
  if (anomalyFlag === "true") chips.push("Ngoại lai ML");
  else if (anomalyFlag === "false") chips.push("Bình thường ML");

  const clusterId = readScalarFilter(filters, ["cluster_id", "clusterId"]);
  if (clusterId !== null) chips.push(`Cụm #${clusterId}`);

  const activeV3Count = V3_NUMERIC_ROUTE_PARAM_KEYS.filter(
    (k) => readScalarFilter(filters, [k]) !== null,
  ).length;
  if (activeV3Count > 0) {
    chips.push(`${activeV3Count} ngưỡng chỉ số V3`);
  }

  const q = readStringFilter(filters, ["q"]);
  if (q) chips.push(`Từ khóa: ${q}`);

  return chips;
}
