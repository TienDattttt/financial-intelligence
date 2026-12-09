import React, { useCallback, useContext, useMemo, useState } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";
import { useQueryClient } from "@tanstack/react-query";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { ApiError } from "@/api/client";
import {
  type MarketChangeItem,
  useMarketChangesQuery,
} from "@/api/queries/overview";
import { sanitizeClientError } from "@/api/sanitizer";
import {
  SAVED_SCREENS_QUERY_KEY,
  WATCHLISTS_QUERY_KEY,
  normalizeWatchlistTicker,
  useAddWatchlistTickerMutation,
  useCreateWatchlistMutation,
  useDeleteWatchlistMutation,
  useImportLocalWatchlistMutation,
  useRemoveWatchlistTickerMutation,
  useRenameWatchlistMutation,
  useWatchlistsQuery,
  type WatchlistResponseItem,
} from "@/api/queries/workspace";
import { useSession } from "@/auth/session-provider";
import { parseWatchlistImportJson } from "@/cache/guest-watchlist-core";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  Button,
  ContinuityTopBar,
  DestructiveConfirmDialog,
  EmptyState,
  ErrorRetry,
  FormField,
  LegalFooter,
  ScrollablePillTabs,
  SkeletonShimmer,
  WatchlistIcon,
  useToast,
  type TabOption,
} from "@/components";
import { useGlobalContext } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  JSON_MIME_TYPE,
  JSON_UTI,
  exportTextFile,
  pickJsonTextFile,
} from "@/utils/export-file-io";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";
import {
  triggerDestructiveWarningHaptic,
  triggerErrorHaptic,
  triggerPrimaryActionHaptic,
} from "@/utils/haptics";
import {
  EnrichedWatchlistTickerRow,
  GuestWatchlistSection,
  TickerAutocompleteChips,
  WatchlistPortfolioRiskStrip,
} from "./guest-watchlist-section";
import { NotesAndScreensSection } from "./notes-and-screens-section";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

export function WatchlistScreen(): React.ReactElement {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const session = useSession();
  const { scope, periodType, lastTicker, setLastTicker } = useGlobalContext();

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const isAuthenticated = session.status === "authenticated";
  const watchlistsQuery = useWatchlistsQuery({ enabled: isAuthenticated });
  const createWatchlistMutation = useCreateWatchlistMutation();
  const renameWatchlistMutation = useRenameWatchlistMutation();
  const deleteWatchlistMutation = useDeleteWatchlistMutation();
  const addTickerMutation = useAddWatchlistTickerMutation();
  const removeTickerMutation = useRemoveWatchlistTickerMutation();
  const importWatchlistMutation = useImportLocalWatchlistMutation();

  const watchlists = useMemo<readonly WatchlistResponseItem[]>(
    () => watchlistsQuery.data?.watchlists ?? [],
    [watchlistsQuery.data?.watchlists],
  );
  const limits = watchlistsQuery.data?.limits;

  const [selectedWatchlistId, setSelectedWatchlistId] = useState<string | null>(null);
  const [selectedNoteTicker, setSelectedNoteTicker] = useState<string | null>(null);

  const [showCreateForm, setShowCreateForm] = useState(false);
  const [createNameDraft, setCreateNameDraft] = useState("");
  const [createNameError, setCreateNameError] = useState<string | null>(null);

  const [showRenameForm, setShowRenameForm] = useState(false);
  const [renameDraft, setRenameDraft] = useState("");
  const [renameError, setRenameError] = useState<string | null>(null);

  const [tickerDraft, setTickerDraft] = useState("");
  const [tickerError, setTickerError] = useState<string | null>(null);

  const [confirmDeleteWl, setConfirmDeleteWl] = useState<WatchlistResponseItem | null>(null);
  const [deleteWlError, setDeleteWlError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [jsonBusy, setJsonBusy] = useState(false);

  const activeWatchlist = useMemo<WatchlistResponseItem | null>(() => {
    if (watchlists.length === 0) return null;
    if (selectedWatchlistId) {
      const match = watchlists.find((w) => w.watchlist_id === selectedWatchlistId);
      if (match) return match;
    }
    return watchlists.find((w) => w.is_default) ?? watchlists[0] ?? null;
  }, [selectedWatchlistId, watchlists]);

  if (activeWatchlist && activeWatchlist.watchlist_id !== selectedWatchlistId) {
    setSelectedWatchlistId(activeWatchlist.watchlist_id);
  }

  const activeTickers = useMemo(
    () => activeWatchlist?.items ?? [],
    [activeWatchlist?.items],
  );
  const marketChangesQuery = useMarketChangesQuery({
    scope,
    periodType,
    limit: 50,
    tickers: activeTickers,
    enabled: isAuthenticated && activeTickers.length > 0,
  });
  const changesMap = useMemo(() => {
    const map = new Map<string, MarketChangeItem>();
    for (const item of marketChangesQuery.data?.items ?? []) {
      map.set(item.ticker.toUpperCase(), item);
    }
    return map;
  }, [marketChangesQuery.data?.items]);

  const noteCandidateTickers = useMemo<string[]>(() => {
    const seen = new Set<string>();
    const combined: string[] = [];
    if (activeWatchlist) {
      for (const ticker of activeWatchlist.items) {
        if (!seen.has(ticker)) {
          seen.add(ticker);
          combined.push(ticker);
        }
      }
    }
    for (const wl of watchlists) {
      for (const ticker of wl.items) {
        if (!seen.has(ticker)) {
          seen.add(ticker);
          combined.push(ticker);
        }
      }
    }
    if (combined.length === 0 && lastTicker) {
      const normalized = normalizeWatchlistTicker(lastTicker);
      if (normalized) combined.push(normalized);
    }
    return combined;
  }, [activeWatchlist, lastTicker, watchlists]);

  if (noteCandidateTickers.length === 0) {
    if (selectedNoteTicker !== null) setSelectedNoteTicker(null);
  } else if (!selectedNoteTicker || !noteCandidateTickers.includes(selectedNoteTicker)) {
    setSelectedNoteTicker(noteCandidateTickers[0] ?? null);
  }

  const watchlistTabs = useMemo<readonly TabOption<string>[]>(
    () =>
      watchlists.map((wl) => ({
        key: wl.watchlist_id,
        label: sanitizeTextVi(wl.name, "Danh sách"),
        badge: wl.items.length,
        testID: `s16-watchlist-tab-${wl.watchlist_id}`,
      })),
    [watchlists],
  );

  const handleRefresh = useCallback(async () => {
    if (!isAuthenticated) return;
    setRefreshing(true);
    try {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: WATCHLISTS_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: SAVED_SCREENS_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: ["workspace", "notes"] }),
      ]);
    } finally {
      setRefreshing(false);
    }
  }, [isAuthenticated, queryClient]);

  const handleCreateWatchlist = useCallback(async () => {
    if (createWatchlistMutation.isPending) return;
    const trimmed = createNameDraft.trim();
    if (!trimmed) {
      void triggerErrorHaptic();
      setCreateNameError("Vui lòng nhập tên danh sách mới.");
      return;
    }
    setCreateNameError(null);
    try {
      const created = await createWatchlistMutation.mutateAsync({ name: trimmed });
      setSelectedWatchlistId(created.watchlist_id);
      setCreateNameDraft("");
      setShowCreateForm(false);
      void triggerPrimaryActionHaptic();
      showToast(`Đã tạo danh sách "${created.name}".`, "success");
    } catch (err) {
      void triggerErrorHaptic();
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setCreateNameError(msg);
    }
  }, [createNameDraft, createWatchlistMutation, showToast]);

  const handleRenameWatchlist = useCallback(async () => {
    if (!activeWatchlist || renameWatchlistMutation.isPending) return;
    const trimmed = renameDraft.trim();
    if (!trimmed) {
      void triggerErrorHaptic();
      setRenameError("Tên danh sách không được để trống.");
      return;
    }
    setRenameError(null);
    try {
      const updated = await renameWatchlistMutation.mutateAsync({
        watchlistId: activeWatchlist.watchlist_id,
        name: trimmed,
      });
      setShowRenameForm(false);
      void triggerPrimaryActionHaptic();
      showToast(`Đã đổi tên thành "${updated.name}".`, "success");
    } catch (err) {
      void triggerErrorHaptic();
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setRenameError(msg);
    }
  }, [activeWatchlist, renameDraft, renameWatchlistMutation, showToast]);

  const handleConfirmDeleteWatchlist = useCallback(async () => {
    if (!confirmDeleteWl || deleteWatchlistMutation.isPending) return;
    setDeleteWlError(null);
    try {
      await deleteWatchlistMutation.mutateAsync(confirmDeleteWl.watchlist_id);
      if (selectedWatchlistId === confirmDeleteWl.watchlist_id) {
        setSelectedWatchlistId(null);
      }
      setConfirmDeleteWl(null);
      void triggerDestructiveWarningHaptic();
      showToast("Đã xóa danh sách theo dõi.", "info");
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setDeleteWlError(msg);
    }
  }, [confirmDeleteWl, deleteWatchlistMutation, selectedWatchlistId, showToast]);

  const handleAddCloudTicker = useCallback(
    async (explicitSymbol?: string) => {
      if (!activeWatchlist || addTickerMutation.isPending) return;
      const normalized = normalizeWatchlistTicker(explicitSymbol ?? tickerDraft);
      if (!normalized) {
        void triggerErrorHaptic();
        setTickerError("Mã chứng khoán chỉ gồm 1–10 ký tự chữ hoặc số (VD: VNM, FPT).");
        return;
      }
      if (activeWatchlist.items.includes(normalized)) {
        void triggerErrorHaptic();
        setTickerError(`Mã ${normalized} đã có trong danh sách này.`);
        return;
      }
      setTickerError(null);
      try {
        await addTickerMutation.mutateAsync({
          watchlistId: activeWatchlist.watchlist_id,
          ticker: normalized,
        });
        setTickerDraft("");
        if (!selectedNoteTicker) {
          setSelectedNoteTicker(normalized);
        }
        void triggerPrimaryActionHaptic();
        showToast(`Đã thêm ${normalized} vào ${activeWatchlist.name}.`, "success");
      } catch (err) {
        void triggerErrorHaptic();
        const msg =
          err instanceof ApiError
            ? err.message
            : sanitizeClientError(err instanceof Error ? err.message : "", 0);
        setTickerError(msg);
      }
    },
    [activeWatchlist, addTickerMutation, selectedNoteTicker, showToast, tickerDraft],
  );

  const handleRemoveCloudTicker = useCallback(
    async (ticker: string) => {
      if (!activeWatchlist || removeTickerMutation.isPending) return;
      try {
        await removeTickerMutation.mutateAsync({
          watchlistId: activeWatchlist.watchlist_id,
          ticker,
        });
        void triggerDestructiveWarningHaptic();
        showToast(`Đã xóa ${ticker} khỏi ${activeWatchlist.name}.`, "info");
      } catch (err) {
        void triggerErrorHaptic();
        const msg =
          err instanceof ApiError
            ? err.message
            : sanitizeClientError(err instanceof Error ? err.message : "", 0);
        showToast(msg, "error");
      }
    },
    [activeWatchlist, removeTickerMutation, showToast],
  );

  const handleOpenCompany = useCallback(
    (ticker: string) => {
      setLastTicker(ticker);
      router.push(`/companies/${encodeURIComponent(ticker)}` as Href);
    },
    [router, setLastTicker],
  );

  const handleCompareActiveWatchlist = useCallback(() => {
    if (!activeWatchlist || activeWatchlist.items.length < 2) return;
    const subset = activeWatchlist.items.slice(0, 5).map(encodeURIComponent).join(",");
    router.push(`/compare?tickers=${subset}` as Href);
  }, [activeWatchlist, router]);

  const handleExportCloudJson = useCallback(async () => {
    if (jsonBusy) return;
    setJsonBusy(true);
    try {
      const itemsToExport = activeWatchlist?.items ?? [];
      await exportTextFile({
        content: JSON.stringify(itemsToExport, null, 2),
        filename: "finintel-watchlist.json",
        mimeType: JSON_MIME_TYPE,
        uti: JSON_UTI,
        dialogTitle: "Xuất danh sách theo dõi (JSON)",
      });
      void triggerPrimaryActionHaptic();
      showToast("Đã xuất tệp finintel-watchlist.json.", "success");
    } catch {
      void triggerErrorHaptic();
      showToast("Không thể xuất tệp JSON danh sách theo dõi.", "error");
    } finally {
      setJsonBusy(false);
    }
  }, [activeWatchlist, jsonBusy, showToast]);

  const handleImportCloudJson = useCallback(async () => {
    if (jsonBusy || importWatchlistMutation.isPending) return;
    setJsonBusy(true);
    try {
      const picked = await pickJsonTextFile();
      if (picked.status === "canceled") {
        return;
      }
      if (picked.status === "error") {
        void triggerErrorHaptic();
        setTickerError(picked.errorVi);
        showToast(picked.errorVi, "error");
        return;
      }
      const parsed = parseWatchlistImportJson(picked.text);
      if (!parsed.ok) {
        void triggerErrorHaptic();
        setTickerError(parsed.errorVi);
        showToast(parsed.errorVi, "error");
        return;
      }
      setTickerError(null);
      const res = await importWatchlistMutation.mutateAsync({ tickers: parsed.tickers });
      setSelectedWatchlistId(res.watchlist.watchlist_id);
      void triggerPrimaryActionHaptic();
      showToast(`Đã nhập ${res.added_count} mã vào danh sách theo dõi Cloud.`, "success");
    } catch (err) {
      void triggerErrorHaptic();
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setTickerError(msg);
      showToast(msg, "error");
    } finally {
      setJsonBusy(false);
    }
  }, [importWatchlistMutation, jsonBusy, showToast]);

  return (
    <View style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar variant="root" />

      <KeyboardAvoidingView
        style={styles.flexOne}
        behavior={
          Platform.OS === "ios"
            ? "padding"
            : Platform.OS === "android"
              ? "height"
              : undefined
        }
      >
        <ScrollView
          style={styles.flexOne}
          keyboardShouldPersistTaps="handled"
          contentInsetAdjustmentBehavior="automatic"
          refreshControl={
            isAuthenticated ? (
              <RefreshControl
                refreshing={refreshing}
                onRefresh={() => {
                  void handleRefresh();
                }}
                tintColor={colors.brand.accentInk}
              />
            ) : undefined
          }
          contentContainerStyle={{
            paddingHorizontal: gutter,
            paddingTop: spacing[3],
            paddingBottom: spacing[8] + insets.bottom,
            gap: spacing[3],
          }}
        >
        <View style={styles.pageTitleRow}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.screenTitle.fontSize,
              lineHeight: typography.scale.screenTitle.lineHeight,
              fontWeight: "700",
            }}
          >
            Danh sách theo dõi
          </Text>
          {isAuthenticated && limits ? (
            <Text
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                },
              ]}
            >
              {`${watchlists.length}/${limits.max_watchlists} danh sách`}
            </Text>
          ) : null}
        </View>

        {session.status === "loading" || session.status === "locked" ? (
          <View testID="s16-loading-skeleton" style={{ gap: spacing[3] }}>
            <SkeletonShimmer height={112} />
            <SkeletonShimmer height={140} />
          </View>
        ) : session.status === "guest" ? (
          <GuestWatchlistSection />
        ) : (
          <View testID="s16-cloud-watchlist-panel" style={{ gap: spacing[3] }}>
            {watchlistsQuery.isLoading && !watchlistsQuery.data ? (
              <View style={{ gap: spacing[3] }}>
                <SkeletonShimmer height={48} />
                <SkeletonShimmer height={160} />
              </View>
            ) : watchlistsQuery.error && !watchlistsQuery.data ? (
              <ErrorRetry
                message={sanitizeClientError(watchlistsQuery.error.message, 0)}
                onRetry={() => {
                  void watchlistsQuery.refetch();
                }}
              />
            ) : !watchlistsQuery.data && watchlistsQuery.fetchStatus === "paused" ? (
              <ErrorRetry
                testID="s16-cloud-offline-retry"
                title="Đang ngoại tuyến · Chưa tải được danh sách"
                message="Thiết bị đang mất kết nối mạng. Vui lòng kết nối lại và thử tải lại danh sách theo dõi."
                onRetry={() => {
                  void watchlistsQuery.refetch();
                }}
              />
            ) : (
              <>
                {watchlistsQuery.error && watchlistsQuery.data ? (
                  <ErrorRetry
                    testID="s16-cloud-refresh-error"
                    title="Không thể làm mới danh sách theo dõi"
                    message={sanitizeClientError(watchlistsQuery.error.message, 0)}
                    onRetry={() => {
                      void watchlistsQuery.refetch();
                    }}
                  />
                ) : null}
                <View
                  style={[
                  styles.card,
                  {
                    backgroundColor: colors.surface.surface,
                    borderColor: colors.border.default,
                    borderRadius: radius.lg,
                    padding: spacing[4],
                    gap: spacing[3],
                  },
                ]}
              >
                <View style={styles.toolbarRow}>
                  <Text
                    style={{
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.sectionTitle.fontSize,
                      lineHeight: typography.scale.sectionTitle.lineHeight,
                      fontWeight: "700",
                      flex: 1,
                    }}
                  >
                    Watchlist Cloud
                  </Text>
                  <Button
                    testID="s16-create-watchlist-btn"
                    title={showCreateForm ? "Đóng" : "+ Tạo mới"}
                    variant="secondary"
                    size="sm"
                    onPress={() => {
                      setShowCreateForm((prev) => !prev);
                      setCreateNameError(null);
                    }}
                  />
                </View>

                <View style={[styles.inlineActionsRow, { gap: spacing[2] }]}>
                  <Button
                    testID="s16-export-json-btn"
                    title="Xuất JSON"
                    variant="secondary"
                    size="sm"
                    disabled={jsonBusy}
                    onPress={() => {
                      void handleExportCloudJson();
                    }}
                  />
                  <Button
                    testID="s16-import-json-btn"
                    title="Nhập JSON"
                    variant="secondary"
                    size="sm"
                    loading={importWatchlistMutation.isPending}
                    disabled={jsonBusy}
                    onPress={() => {
                      void handleImportCloudJson();
                    }}
                  />
                </View>

                {showCreateForm ? (
                  <View
                    style={[
                      styles.inlinePanel,
                      {
                        backgroundColor: colors.surface.surfaceMuted,
                        borderColor: colors.border.default,
                        borderRadius: radius.md,
                        padding: spacing[3],
                        gap: spacing[2],
                      },
                    ]}
                  >
                    <FormField
                      testID="s16-create-watchlist-input"
                      label="Tên danh sách mới"
                      value={createNameDraft}
                      onChangeText={(next) => {
                        setCreateNameDraft(next);
                        if (createNameError) setCreateNameError(null);
                      }}
                      placeholder="VD: Hóa chất & Vật liệu"
                      maxLength={60}
                      errorText={createNameError}
                    />
                    <View style={[styles.inlineActionsRow, { gap: spacing[2] }]}>
                      <Button
                        testID="s16-create-watchlist-submit"
                        title="Tạo danh sách"
                        variant="primary"
                        size="sm"
                        loading={createWatchlistMutation.isPending}
                        onPress={() => {
                          void handleCreateWatchlist();
                        }}
                      />
                      <Button
                        title="Hủy"
                        variant="ghost"
                        size="sm"
                        onPress={() => {
                          setShowCreateForm(false);
                          setCreateNameError(null);
                        }}
                      />
                    </View>
                  </View>
                ) : null}

                {watchlistTabs.length > 0 && activeWatchlist ? (
                  <ScrollablePillTabs
                    testID="s16-watchlist-tabs"
                    options={watchlistTabs}
                    value={activeWatchlist.watchlist_id}
                    onChange={(nextId) => {
                      setSelectedWatchlistId(nextId);
                      setShowRenameForm(false);
                      setRenameError(null);
                      setTickerError(null);
                    }}
                  />
                ) : null}

                {!activeWatchlist ? (
                  <EmptyState
                    testID="s16-cloud-empty-watchlists"
                    icon={<WatchlistIcon size={22} color={colors.ink.muted} />}
                    title="Chưa có danh sách theo dõi"
                    description="Tạo danh sách đầu tiên để bắt đầu theo dõi các doanh nghiệp và đồng bộ trên mọi thiết bị."
                    actionLabel="Tạo danh sách ngay"
                    onAction={() => setShowCreateForm(true)}
                  />
                ) : (
                  <>
                    <View style={[styles.toolbarRow, { gap: spacing[2] }]}>
                      <View style={[styles.inlineActionsRow, { gap: spacing[2] }]}>
                        <Button
                          testID="s16-rename-watchlist-btn"
                          title="Đổi tên"
                          variant="secondary"
                          size="sm"
                          onPress={() => {
                            setRenameDraft(activeWatchlist.name);
                            setRenameError(null);
                            setShowRenameForm((prev) => !prev);
                          }}
                        />
                        {!activeWatchlist.is_default ? (
                          <Button
                            testID="s16-delete-watchlist-btn"
                            title="Xóa danh sách"
                            variant="destructive"
                            size="sm"
                            onPress={() => {
                              setDeleteWlError(null);
                              setConfirmDeleteWl(activeWatchlist);
                            }}
                          />
                        ) : null}
                      </View>
                      {limits ? (
                        <Text
                          testID="s16-cloud-item-counter"
                          style={[
                            TABULAR_NUMS_STYLE,
                            {
                              color: colors.ink.muted,
                              fontFamily: typography.fontFamily.monoPrimary,
                              fontSize: typography.scale.caption.fontSize,
                              fontWeight: "600",
                            },
                          ]}
                        >
                          {`${activeWatchlist.items.length}/${limits.max_items_per_watchlist} mã`}
                        </Text>
                      ) : null}
                    </View>

                    {showRenameForm ? (
                      <View
                        style={[
                          styles.inlinePanel,
                          {
                            backgroundColor: colors.surface.surfaceMuted,
                            borderColor: colors.border.default,
                            borderRadius: radius.md,
                            padding: spacing[3],
                            gap: spacing[2],
                          },
                        ]}
                      >
                        <FormField
                          testID="s16-rename-watchlist-input"
                          label="Tên danh sách"
                          value={renameDraft}
                          onChangeText={(next) => {
                            setRenameDraft(next);
                            if (renameError) setRenameError(null);
                          }}
                          maxLength={60}
                          errorText={renameError}
                        />
                        <View style={[styles.inlineActionsRow, { gap: spacing[2] }]}>
                          <Button
                            testID="s16-rename-watchlist-submit"
                            title="Lưu tên"
                            variant="primary"
                            size="sm"
                            loading={renameWatchlistMutation.isPending}
                            onPress={() => {
                              void handleRenameWatchlist();
                            }}
                          />
                          <Button
                            title="Hủy"
                            variant="ghost"
                            size="sm"
                            onPress={() => {
                              setShowRenameForm(false);
                              setRenameError(null);
                            }}
                          />
                        </View>
                      </View>
                    ) : null}

                    <View style={[styles.addRow, { gap: spacing[2] }]}>
                      <View style={styles.flexOne}>
                        <FormField
                          testID="s16-cloud-ticker-input"
                          label="Thêm mã vào danh sách"
                          value={tickerDraft}
                          onChangeText={(next) => {
                            setTickerDraft(next);
                            if (tickerError) setTickerError(null);
                          }}
                          placeholder="VD: VNM, DGC, HPG"
                          monospace
                          autoCapitalize="characters"
                          autoCorrect={false}
                          maxLength={10}
                          returnKeyType="done"
                          onSubmitEditing={() => {
                            void handleAddCloudTicker();
                          }}
                        />
                      </View>
                      <View style={styles.addBtnWrap}>
                        <Button
                          testID="s16-cloud-add-btn"
                          title="Thêm"
                          variant="secondary"
                          size="md"
                          loading={addTickerMutation.isPending}
                          onPress={() => {
                            void handleAddCloudTicker();
                          }}
                        />
                      </View>
                    </View>

                    <TickerAutocompleteChips
                      query={tickerDraft}
                      existingTickers={activeWatchlist.items}
                      testIDPrefix="s16-cloud-suggest"
                      onSelect={(symbol) => {
                        void handleAddCloudTicker(symbol);
                      }}
                    />

                    {tickerError ? (
                      <Text
                        testID="s16-cloud-ticker-error"
                        accessibilityLiveRegion="polite"
                        style={{
                          color: colors.risk.high,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.caption.fontSize,
                        }}
                      >
                        {tickerError}
                      </Text>
                    ) : null}

                    {activeWatchlist.items.length > 0 ? (
                      <WatchlistPortfolioRiskStrip
                        tickers={activeWatchlist.items}
                        changesMap={changesMap}
                        onCompare={handleCompareActiveWatchlist}
                      />
                    ) : null}

                    {activeWatchlist.items.length === 0 ? (
                      <EmptyState
                        testID="s16-cloud-empty-tickers"
                        title="Danh sách chưa có mã"
                        description="Nhập mã cổ phiếu ở ô phía trên để theo dõi doanh nghiệp."
                      />
                    ) : (
                      <View
                        style={[
                          styles.insetGroup,
                          {
                            borderColor: colors.border.default,
                            borderRadius: radius.md,
                          },
                        ]}
                      >
                        {activeWatchlist.items.map((ticker, idx) => (
                          <EnrichedWatchlistTickerRow
                            key={ticker}
                            ticker={ticker}
                            change={changesMap.get(ticker.toUpperCase())}
                            isLast={idx === activeWatchlist.items.length - 1}
                            isNoteTarget={selectedNoteTicker === ticker}
                            tickerTestID={`s16-cloud-ticker-${ticker}`}
                            noteTestID={`s16-cloud-select-note-${ticker}`}
                            removeTestID={`s16-cloud-remove-${ticker}`}
                            removeAccessibilityLabel={`Xóa ${ticker} khỏi ${activeWatchlist.name}`}
                            onOpenCompany={() => handleOpenCompany(ticker)}
                            onSelectNote={() => setSelectedNoteTicker(ticker)}
                            onRemove={() => {
                              void handleRemoveCloudTicker(ticker);
                            }}
                          />
                        ))}
                      </View>
                    )}
                  </>
                )}
                </View>
              </>
            )}

            <NotesAndScreensSection
              availableTickers={noteCandidateTickers}
              selectedTicker={selectedNoteTicker}
              onSelectTicker={setSelectedNoteTicker}
            />
          </View>
        )}

        <LegalFooter />
        </ScrollView>
      </KeyboardAvoidingView>

      <DestructiveConfirmDialog
        testID="s16-delete-watchlist-dialog"
        visible={Boolean(confirmDeleteWl)}
        title="Xóa danh sách theo dõi"
        description={
          confirmDeleteWl
            ? `Danh sách "${sanitizeTextVi(confirmDeleteWl.name)}" và toàn bộ mã bên trong sẽ bị xóa khỏi tài khoản.`
            : ""
        }
        confirmLabel="Xóa danh sách"
        loading={deleteWatchlistMutation.isPending}
        errorMessage={deleteWlError}
        onCancel={() => {
          setConfirmDeleteWl(null);
          setDeleteWlError(null);
        }}
        onConfirm={handleConfirmDeleteWatchlist}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
    minWidth: 0,
  },
  pageTitleRow: {
    flexDirection: "row",
    alignItems: "baseline",
    justifyContent: "space-between",
    gap: 8,
  },
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  toolbarRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  inlinePanel: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  inlineActionsRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
  },
  addRow: {
    flexDirection: "row",
    alignItems: "flex-end",
  },
  addBtnWrap: {
    paddingBottom: 1,
  },
  insetGroup: {
    borderWidth: 1,
    borderCurve: "continuous",
    overflow: "hidden",
  },
});
