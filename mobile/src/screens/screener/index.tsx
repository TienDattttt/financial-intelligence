import React, { useCallback, useMemo, useRef, useState } from "react";
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  useWindowDimensions,
} from "react-native";
import { FlashList } from "@shopify/flash-list";
import { useRouter, type Href } from "expo-router";

import { useMetaPeriodsQuery } from "@/api/queries/meta-and-issuers";
import {
  SCREENER_SEARCH_MAX_LENGTH,
  countActiveScreenerFilters,
  useInfiniteScreenerQuery,
  useScreenerFilters,
  type ScreenerItem,
  type ScreenerRouteFilterParams,
  type ScreenerSortBy,
} from "@/api/queries/screener";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  CloseIcon,
  CompanyListCard,
  ContinuityTopBar,
  EmptyState,
  ErrorRetry,
  LegalFooter,
  PinnedDataTable,
  RiskTierBadge,
  SearchIcon,
  SegmentedTabs,
  SkeletonShimmer,
  SlidersIcon,
  useToast,
  type ContinuitySheetRef,
  type TabOption,
} from "@/components";
import { ScreenerScatterSkia } from "@/components/charts/screener-scatter-skia";
import { STATEMENT_SCOPE_LABELS, useGlobalContext } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatPeriodLabelVi,
} from "@/utils/format-vn";
import {
  triggerErrorHaptic,
  triggerFilterToggleHaptic,
  triggerPrimaryActionHaptic,
} from "@/utils/haptics";
import { ScreenerFilterSheet } from "./filter-sheet";
import {
  MAX_COMPARE_TICKERS,
  MIN_COMPARE_TICKERS,
  SCREENER_TABLE_COLUMNS,
  ScreenerCompareBar,
  ScreenerListFooter,
} from "./screener-parts";

export type ScreenerViewMode = "cards" | "table" | "scatter";

const VIEW_MODE_OPTIONS: readonly TabOption<ScreenerViewMode>[] = [
  { key: "cards", label: "Thẻ", testID: "s06-view-tabs-cards" },
  { key: "table", label: "Bảng", testID: "s06-view-tabs-table" },
  { key: "scatter", label: "Phân tán", testID: "s06-view-tabs-scatter" },
];

const SORT_OPTIONS: readonly { readonly key: ScreenerSortBy; readonly label: string }[] = [
  { key: "calibrated_distress_prob", label: "XS kiệt quệ" },
  { key: "altman_z_double_prime", label: "Z″" },
  { key: "piotroski_f_score", label: "F-Score" },
  { key: "roe_total", label: "ROE" },
  { key: "red_flag_count", label: "Cờ đỏ" },
  { key: "ticker", label: "Mã CK" },
];

export interface ScreenerScreenProps {
  readonly initialSector?: string | null;
  readonly initialRouteFilters?: ScreenerRouteFilterParams | null;
  readonly onClearSectorParam?: () => void;
  readonly onClearRouteParams?: () => void;
}

function ScreenerLoadingSkeleton({ gutter }: { readonly gutter: number }): React.ReactElement {
  const { spacing } = useTheme();
  return (
    <View style={{ paddingHorizontal: gutter, paddingTop: spacing[2], gap: spacing[3] }}>
      <SkeletonShimmer height={128} />
      <SkeletonShimmer height={128} />
      <SkeletonShimmer height={128} />
    </View>
  );
}

export function ScreenerScreen({
  initialSector = null,
  initialRouteFilters = null,
  onClearSectorParam,
  onClearRouteParams,
}: ScreenerScreenProps): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const { colors, platform, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const { scope, periodType, periodEndDate, setLastTicker } = useGlobalContext();

  const filterSheetRef = useRef<ContinuitySheetRef | null>(null);
  const [viewMode, setViewMode] = useState<ScreenerViewMode>("cards");
  const [selectedTickers, setSelectedTickers] = useState<string[]>([]);

  const resolvedRouteParams = useMemo<string | null | ScreenerRouteFilterParams>(() => {
    if (!initialRouteFilters) return initialSector;
    return {
      ...initialRouteFilters,
      sector: initialRouteFilters.sector ?? initialSector,
    };
  }, [initialRouteFilters, initialSector]);

  const {
    filters,
    setSearchQuery,
    applyFilters,
    resetFilters,
    clearSector,
    setSort,
  } = useScreenerFilters(resolvedRouteParams, onClearSectorParam, onClearRouteParams);

  const metaQuery = useMetaPeriodsQuery();
  const screenerQuery = useInfiniteScreenerQuery({
    scope,
    periodType,
    periodEndDate,
    filters,
  });

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const items = useMemo<ScreenerItem[]>(() => {
    const pages = screenerQuery.data?.pages;
    if (!pages || pages.length === 0) return [];
    const seen = new Set<string>();
    const combined: ScreenerItem[] = [];
    for (const page of pages) {
      for (const item of page.items) {
        if (!seen.has(item.ticker)) {
          seen.add(item.ticker);
          combined.push(item);
        }
      }
    }
    return combined;
  }, [screenerQuery.data?.pages]);

  const totalCount = screenerQuery.data?.pages[0]?.total ?? items.length;
  const activeFilterCount = useMemo(
    () => countActiveScreenerFilters(filters),
    [filters],
  );

  const activeSectorLabel = useMemo(() => {
    if (!filters.icbCodeLevel2) return null;
    const match = metaQuery.data?.sectors_level2.find(
      (sec) => sec.icb_code_level2 === filters.icbCodeLevel2,
    );
    return match
      ? sanitizeTextVi(match.icb_name_level2, filters.icbCodeLevel2)
      : filters.icbCodeLevel2;
  }, [filters.icbCodeLevel2, metaQuery.data?.sectors_level2]);

  const handleOpenCompany = useCallback(
    (ticker: string) => {
      const cleaned = ticker.trim().toUpperCase();
      if (!cleaned) return;
      setLastTicker(cleaned);
      router.push(`/companies/${encodeURIComponent(cleaned)}` as Href);
    },
    [router, setLastTicker],
  );

  const handleToggleCompare = useCallback(
    (ticker: string) => {
      const normalized = ticker.trim().toUpperCase();
      if (!normalized) return;

      if (selectedTickers.includes(normalized)) {
        void triggerFilterToggleHaptic();
        setSelectedTickers((curr) => curr.filter((t) => t !== normalized));
        return;
      }

      if (selectedTickers.length >= MAX_COMPARE_TICKERS) {
        void triggerErrorHaptic();
        showToast(
          `Chỉ chọn tối đa ${MAX_COMPARE_TICKERS} doanh nghiệp để so sánh.`,
          "info",
        );
        return;
      }

      void triggerFilterToggleHaptic();
      setSelectedTickers((curr) =>
        curr.includes(normalized) || curr.length >= MAX_COMPARE_TICKERS
          ? curr
          : [...curr, normalized],
      );
    },
    [selectedTickers, showToast],
  );

  const handleOpenCompare = useCallback(() => {
    if (selectedTickers.length < MIN_COMPARE_TICKERS) return;
    void triggerPrimaryActionHaptic();
    const query = selectedTickers.map((t) => encodeURIComponent(t)).join(",");
    router.push(`/compare?tickers=${query}` as Href);
  }, [router, selectedTickers]);

  const handleLoadMore = useCallback(() => {
    if (screenerQuery.hasNextPage && !screenerQuery.isFetchingNextPage) {
      void screenerQuery.fetchNextPage();
    }
  }, [screenerQuery]);

  const handleOpenFilterSheet = useCallback(() => {
    void triggerFilterToggleHaptic();
    filterSheetRef.current?.present();
  }, []);

  const showCompareBar = selectedTickers.length >= MIN_COMPARE_TICKERS;
  const bottomSpacer = showCompareBar ? 88 : spacing[6];

  const listFooter = useMemo(
    () => (
      <ScreenerListFooter
        itemsCount={items.length}
        totalCount={totalCount}
        hasNextPage={Boolean(screenerQuery.hasNextPage)}
        isFetchingNextPage={screenerQuery.isFetchingNextPage}
        isFetchNextPageError={screenerQuery.isFetchNextPageError}
        bottomSpacer={bottomSpacer}
        onLoadMore={handleLoadMore}
      />
    ),
    [
      bottomSpacer,
      handleLoadMore,
      items.length,
      screenerQuery.hasNextPage,
      screenerQuery.isFetchNextPageError,
      screenerQuery.isFetchingNextPage,
      totalCount,
    ],
  );

  const renderCardItem = useCallback(
    ({ item }: { item: ScreenerItem }) => {
      const isSelected = selectedTickers.includes(item.ticker);
      return (
        <View style={{ paddingHorizontal: gutter, marginBottom: spacing["2_5"] }}>
          <CompanyListCard
            testID={`s06-card-${item.ticker}`}
            ticker={item.ticker}
            companyName={sanitizeTextVi(item.company_name_vn, item.ticker)}
            exchange={item.exchange}
            sectorName={sanitizeTextVi(item.icb_name_level2, "")}
            riskTier={item.risk_tier}
            calibratedDistressProb={item.calibrated_distress_prob}
            altmanZDoublePrime={item.altman_z_double_prime}
            beneishM8Score={item.beneish_m8_score}
            piotroskiFScore={item.piotroski_f_score}
            roeTotal={item.roe_total}
            roeTotalFlag={item.roe_total_flag}
            redFlagCount={item.red_flag_count}
            criticalRedFlagCount={item.critical_red_flag_count}
            compareSelected={isSelected}
            compareDisabled={false}
            onToggleCompare={() => handleToggleCompare(item.ticker)}
            onPress={() => handleOpenCompany(item.ticker)}
          />
        </View>
      );
    },
    [gutter, handleOpenCompany, handleToggleCompare, selectedTickers, spacing],
  );

  const maxCellScale = typography.numericRules.dynamicType.tableCellMaxScale;

  const renderPinnedTableCell = useCallback(
    (row: ScreenerItem) => (
      <View style={{ gap: 2 }}>
        <View style={styles.pinnedTopRow}>
          <Text
            numberOfLines={1}
            maxFontSizeMultiplier={maxCellScale}
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.cardTitle.fontSize,
                fontWeight: "700",
              },
            ]}
          >
            {row.ticker}
          </Text>
          {row.exchange ? (
            <Text
              numberOfLines={1}
              maxFontSizeMultiplier={maxCellScale}
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                // optical: 10px exchange micro-label beside pinned ticker
                fontSize: 10,
              }}
            >
              {row.exchange}
            </Text>
          ) : null}
        </View>
        <RiskTierBadge tier={row.risk_tier} compact />
      </View>
    ),
    [
      colors.ink.primary,
      colors.ink.subtle,
      maxCellScale,
      typography.fontFamily.monoPrimary,
      typography.fontFamily.sansPrimary,
      typography.scale.cardTitle.fontSize,
    ],
  );

  const periodLabel = formatPeriodLabelVi(periodEndDate, periodType);
  const scopeLabel = STATEMENT_SCOPE_LABELS[scope];
  const isInitialLoading = screenerQuery.isLoading && items.length === 0;
  const isInitialError = screenerQuery.isError && items.length === 0;
  const isInitialPaused =
    !isInitialError && items.length === 0 && screenerQuery.fetchStatus === "paused";

  return (
    <View
      testID="s06-screener-screen"
      style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}
    >
      <ContinuityTopBar variant="root" />

      <View
        style={{
          paddingHorizontal: gutter,
          paddingTop: spacing[3],
          paddingBottom: spacing[2],
          gap: spacing["2_5"],
        }}
      >
        <View style={styles.titleRow}>
          <View style={styles.titleCol}>
            <Text
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.screenTitle.fontSize,
                lineHeight: typography.scale.screenTitle.lineHeight,
                fontWeight: "700",
              }}
            >
              Sàng lọc doanh nghiệp
            </Text>
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                lineHeight: typography.scale.bodyCompact.lineHeight,
              }}
            >
              {`${scopeLabel} · ${periodLabel} · ${formatIntegerVi(totalCount)} kết quả`}
            </Text>
          </View>
        </View>

        <View style={[styles.searchFilterRow, { gap: spacing[2] }]}>
          <View
            style={[
              styles.searchBox,
              {
                backgroundColor: colors.surface.surface,
                borderColor: colors.border.strong,
                borderRadius: radius.md,
                paddingHorizontal: spacing["2_5"],
                gap: spacing[2],
              },
            ]}
          >
            <SearchIcon size={16} color={colors.ink.subtle} />
            <TextInput
              testID="s06-search-input"
              value={filters.q}
              onChangeText={setSearchQuery}
              maxLength={SCREENER_SEARCH_MAX_LENGTH}
              placeholder="Lọc mã CK hoặc tên công ty..."
              placeholderTextColor={colors.ink.subtle}
              autoCapitalize="characters"
              autoCorrect={false}
              returnKeyType="search"
              accessibilityLabel="Tìm kiếm doanh nghiệp trong bộ lọc"
              style={[
                styles.searchInput,
                {
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.bodyCompact.fontSize,
                },
              ]}
            />
            {filters.q.length > 0 ? (
              <Pressable
                onPress={() => setSearchQuery("")}
                hitSlop={8}
                accessibilityRole="button"
                accessibilityLabel="Xóa từ khóa tìm kiếm"
                style={styles.clearSearchBtn}
              >
                <CloseIcon size={14} color={colors.ink.muted} />
              </Pressable>
            ) : null}
          </View>

          <Pressable
            testID="s06-filter-btn"
            onPress={handleOpenFilterSheet}
            accessibilityRole="button"
            accessibilityLabel={`Mở bộ lọc đa tiêu chí${activeFilterCount > 0 ? `, đang bật ${activeFilterCount} tiêu chí` : ""}`}
            style={({ pressed }) => [
              styles.filterBtn,
              {
                backgroundColor:
                  activeFilterCount > 0
                    ? colors.brand.accentSoft
                    : pressed
                      ? colors.surface.surfaceHover
                      : colors.surface.surface,
                borderColor:
                  activeFilterCount > 0
                    ? colors.brand.accentInk
                    : colors.border.strong,
                borderRadius: radius.md,
                paddingHorizontal: spacing[3],
                gap: spacing["1_5"],
              },
            ]}
          >
            <SlidersIcon
              size={16}
              color={activeFilterCount > 0 ? colors.brand.accentInk : colors.ink.primary}
            />
            <Text
              style={{
                color: activeFilterCount > 0 ? colors.brand.accentInk : colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                fontWeight: "600",
              }}
            >
              {activeFilterCount > 0 ? `Lọc (${activeFilterCount})` : "Bộ lọc"}
            </Text>
          </Pressable>
        </View>

        {activeSectorLabel || activeFilterCount > 0 ? (
          <ScrollView
            horizontal
            keyboardShouldPersistTaps="handled"
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={[styles.activeChipsRow, { gap: spacing[2] }]}
          >
            {activeSectorLabel ? (
              <Pressable
                testID="s06-active-sector-chip"
                onPress={clearSector}
                accessibilityRole="button"
                accessibilityLabel={`Xóa lọc ngành ${activeSectorLabel}`}
                style={[
                  styles.activeChip,
                  {
                    backgroundColor: colors.brand.accentSoft,
                    borderColor: colors.brand.accentInk,
                    borderRadius: radius.pill,
                    paddingHorizontal: spacing["2_5"],
                    gap: spacing[1],
                  },
                ]}
              >
                <Text
                  style={{
                    color: colors.brand.accentInk,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "600",
                  }}
                >
                  {`Ngành: ${activeSectorLabel}`}
                </Text>
                <CloseIcon size={12} color={colors.brand.accentInk} />
              </Pressable>
            ) : null}

            {activeFilterCount > 0 ? (
              <Pressable
                testID="s06-reset-all-chip"
                onPress={resetFilters}
                accessibilityRole="button"
                accessibilityLabel="Xóa tất cả bộ lọc"
                style={[
                  styles.activeChip,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: colors.border.strong,
                    borderRadius: radius.pill,
                    paddingHorizontal: spacing["2_5"],
                  },
                ]}
              >
                <Text
                  style={{
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "600",
                  }}
                >
                  Đặt lại bộ lọc
                </Text>
              </Pressable>
            ) : null}
          </ScrollView>
        ) : null}

        <SegmentedTabs
          testID="s06-view-tabs"
          options={VIEW_MODE_OPTIONS}
          value={viewMode}
          onChange={setViewMode}
        />

        <ScrollView
          horizontal
          keyboardShouldPersistTaps="handled"
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={[styles.sortRow, { gap: spacing["1_5"] }]}
        >
          {SORT_OPTIONS.map((opt) => {
            const isSorted = filters.sortBy === opt.key;
            const dirLabel = isSorted ? (filters.sortDir === "asc" ? " ↑" : " ↓") : "";
            return (
              <Pressable
                key={opt.key}
                testID={`s06-sort-${opt.key}`}
                onPress={() => {
                  void triggerFilterToggleHaptic();
                  setSort(opt.key);
                }}
                hitSlop={{ top: 4, bottom: 4 }}
                accessibilityRole="button"
                accessibilityLabel={`Sắp xếp theo ${opt.label}${isSorted ? (filters.sortDir === "asc" ? ", tăng dần" : ", giảm dần") : ""}`}
                accessibilityState={{ selected: isSorted }}
                style={[
                  styles.sortChip,
                  {
                    backgroundColor: isSorted
                      ? colors.brand.accentSoft
                      : colors.surface.surface,
                    borderColor: isSorted ? colors.brand.accentInk : colors.border.default,
                    borderRadius: radius.pill,
                    paddingHorizontal: spacing["2_5"],
                  },
                ]}
              >
                <Text
                  style={{
                    color: isSorted ? colors.brand.accentInk : colors.ink.muted,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: isSorted ? "700" : "500",
                  }}
                >
                  {`${opt.label}${dirLabel}`}
                </Text>
              </Pressable>
            );
          })}
        </ScrollView>
      </View>

      {isInitialLoading ? (
        <ScreenerLoadingSkeleton gutter={gutter} />
      ) : isInitialError ? (
        <View style={{ paddingHorizontal: gutter, gap: spacing[4] }}>
          <ErrorRetry
            testID="s06-error-retry"
            title="Không thể tải danh sách sàng lọc"
            message={screenerQuery.error?.message ?? "Đã xảy ra sự cố kết nối."}
            onRetry={() => {
              void screenerQuery.refetch();
            }}
          />
          <LegalFooter />
        </View>
      ) : isInitialPaused ? (
        <View style={{ paddingHorizontal: gutter, gap: spacing[4] }}>
          <ErrorRetry
            testID="s06-offline-retry"
            title="Đang ngoại tuyến · Chưa có dữ liệu lưu sẵn"
            message="Thiết bị đang mất kết nối mạng và chưa có bản lưu danh sách sàng lọc phù hợp."
            onRetry={() => {
              void screenerQuery.refetch();
            }}
          />
          <LegalFooter />
        </View>
      ) : items.length === 0 ? (
        <ScrollView
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{ paddingHorizontal: gutter, gap: spacing[4] }}
        >
          <EmptyState
            testID="s06-empty-state"
            title="Không tìm thấy doanh nghiệp phù hợp"
            description="Thử nới lỏng khoảng chỉ số hoặc xóa bớt tiêu chí lọc để mở rộng danh sách."
            actionLabel="Đặt lại bộ lọc"
            onAction={resetFilters}
          />
          <LegalFooter />
        </ScrollView>
      ) : viewMode === "cards" ? (
        <FlashList
          testID="s06-cards-list"
          data={items}
          keyExtractor={(item) => item.ticker}
          renderItem={renderCardItem}
          extraData={selectedTickers}
          onEndReached={handleLoadMore}
          onEndReachedThreshold={0.4}
          ListFooterComponent={
            <View style={{ paddingHorizontal: gutter }}>{listFooter}</View>
          }
        />
      ) : viewMode === "table" ? (
        <View style={[styles.flexOne, { paddingHorizontal: gutter }]}>
          <PinnedDataTable
            testID="s06-pinned-table"
            data={items}
            keyExtractor={(item) => item.ticker}
            pinnedColumnHeader="Mã / Rủi ro"
            renderPinnedCell={renderPinnedTableCell}
            getRowTitle={(row) =>
              `${row.ticker} · ${sanitizeTextVi(row.company_name_vn, row.ticker)}`
            }
            getRowSubtitle={(row) =>
              [row.exchange, sanitizeTextVi(row.icb_name_level2, "")]
                .filter(Boolean)
                .join(" · ") || null
            }
            columns={SCREENER_TABLE_COLUMNS}
            sortBy={filters.sortBy}
            sortDir={filters.sortDir}
            onSortChange={(colKey) => setSort(colKey as ScreenerSortBy)}
            onRowPress={(row) => handleOpenCompany(row.ticker)}
            onEndReached={handleLoadMore}
            ListFooterComponent={listFooter}
          />
        </View>
      ) : (
        <ScrollView
          testID="s06-scatter-scroll"
          keyboardShouldPersistTaps="handled"
          style={styles.flexOne}
          contentContainerStyle={{
            paddingHorizontal: gutter,
            gap: spacing[3],
          }}
        >
          <ScreenerScatterSkia
            testID="s06-scatter-chart"
            items={items}
            onSelectTicker={handleOpenCompany}
          />
          {listFooter}
        </ScrollView>
      )}

      {showCompareBar ? (
        <ScreenerCompareBar
          selectedTickers={selectedTickers}
          gutter={gutter}
          onClear={() => setSelectedTickers([])}
          onCompare={handleOpenCompare}
        />
      ) : null}

      <ScreenerFilterSheet
        sheetRef={filterSheetRef}
        filters={filters}
        onApply={applyFilters}
        onReset={resetFilters}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
  },
  titleRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  titleCol: {
    flex: 1,
    minWidth: 0,
  },
  searchFilterRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  searchBox: {
    flex: 1,
    minHeight: 44,
    borderWidth: 1,
    borderCurve: "continuous",
    flexDirection: "row",
    alignItems: "center",
  },
  searchInput: {
    flex: 1,
    minWidth: 0,
    minHeight: 40,
  },
  clearSearchBtn: {
    minWidth: 28,
    minHeight: 28,
    alignItems: "center",
    justifyContent: "center",
  },
  filterBtn: {
    minHeight: 44,
    minWidth: 44,
    borderWidth: 1,
    borderCurve: "continuous",
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
  },
  activeChipsRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  activeChip: {
    minHeight: 32,
    flexDirection: "row",
    alignItems: "center",
    borderWidth: 1,
  },
  sortRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  sortChip: {
    minHeight: 32,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  pinnedTopRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
  },
});
