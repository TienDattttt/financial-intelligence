import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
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

import { ApiError } from "@/api/client";
import { useMetaPeriodsQuery } from "@/api/queries/meta-and-issuers";
import {
  SCREENER_SEARCH_MAX_LENGTH,
  SCREENER_SORT_OPTIONS,
  buildScreenerCsvExportPath,
  buildScreenerQueryParams,
  buildScreenerXlsxExportPath,
  countActiveScreenerFilters,
  useInfiniteScreenerQuery,
  useScreenerFilters,
  type ScreenerFiltersState,
  type ScreenerItem,
  type ScreenerRouteFilterParams,
  type ScreenerSortBy,
} from "@/api/queries/screener";
import { sanitizeClientError } from "@/api/sanitizer";
import { useOptionalSession } from "@/auth/session-provider";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  ChevronDownIcon,
  CloseIcon,
  CompanyListCard,
  ContinuityTopBar,
  EmptyState,
  ErrorRetry,
  LegalFooter,
  PinnedDataTable,
  RiskTierBadge,
  ScrollablePillTabs,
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
  CSV_MIME_TYPE,
  CSV_UTI,
  XLSX_MIME_TYPE,
  XLSX_UTI,
  downloadBinaryExportFile,
} from "@/utils/export-file-io";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatNumberVi,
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
  SCREENER_TABLE_COLUMN_GROUP_OPTIONS,
  ScreenerCompareBar,
  ScreenerListFooter,
  ScreenerPresetsSheet,
  ScreenerSortSheet,
  getScreenerTableColumnsForGroup,
  type ScreenerTableColumnGroup,
} from "./screener-parts";

export type ScreenerViewMode = "cards" | "table" | "scatter";

const SCREENER_SEARCH_DEBOUNCE_MS = 200;
const keyExtractor = (item: ScreenerItem): string => item.ticker;

const VIEW_MODE_OPTIONS: readonly TabOption<ScreenerViewMode>[] = [
  { key: "cards", label: "Thẻ", testID: "s06-view-tabs-cards" },
  { key: "table", label: "Bảng", testID: "s06-view-tabs-table" },
  { key: "scatter", label: "Phân tán", testID: "s06-view-tabs-scatter" },
];

const ALTMAN_CHIP_LABELS: Readonly<Record<string, string>> = {
  SAFE_ZONE: "Z″ An toàn",
  GREY_ZONE: "Z″ Vùng xám",
  DISTRESS_ZONE: "Z″ Nguy cơ",
};

const BENEISH_CHIP_LABELS: Readonly<Record<string, string>> = {
  VALID: "Beneish: Hợp lệ",
  HIGH_MANIPULATION_RISK_SCREEN: "Nghi vấn LN",
  MIXED_TAXONOMY: "Giao thời chuẩn mực",
};

interface ActiveFilterChipItem {
  readonly key: string;
  readonly testID: string;
  readonly label: string;
  readonly onRemove: () => void;
}

const RANGE_CHIP_SPECS: readonly {
  readonly key: string;
  readonly testID: string;
  readonly label: string;
  readonly minK: keyof ScreenerFiltersState;
  readonly maxK: keyof ScreenerFiltersState;
  readonly unit?: string;
  readonly decimals?: number;
}[] = [
  { key: "pd", testID: "s06-active-pd-chip", label: "1Y PD", minK: "minDistressProbPct", maxK: "maxDistressProbPct", unit: "%", decimals: 1 },
  { key: "redFlags", testID: "s06-active-redflags-chip", label: "Cờ đỏ", minK: "minRedFlags", maxK: "maxRedFlags" },
  { key: "roe", testID: "s06-active-roe-chip", label: "ROE", minK: "minRoePct", maxK: "maxRoePct", unit: "%" },
  { key: "roa", testID: "s06-active-roa-chip", label: "ROA", minK: "minRoaPct", maxK: "maxRoaPct", unit: "%" },
  { key: "revYoy", testID: "s06-active-revyoy-chip", label: "DT YoY", minK: "minRevenueGrowthYoyPct", maxK: "maxRevenueGrowthYoyPct", unit: "%" },
  { key: "de", testID: "s06-active-de-chip", label: "Nợ/VCSH", minK: "minDebtToEquity", maxK: "maxDebtToEquity", unit: "×", decimals: 1 },
  { key: "liabAssets", testID: "s06-active-liab-chip", label: "Nợ/TS", minK: "minLiabilitiesToAssetsPct", maxK: "maxLiabilitiesToAssetsPct", unit: "%" },
  { key: "cfo", testID: "s06-active-cfo-chip", label: "CFO", minK: "minCfoTtmBn", maxK: "maxCfoTtmBn", unit: " tỷ" },
  { key: "pe", testID: "s06-active-pe-chip", label: "P/E", minK: "minPeTtm", maxK: "maxPeTtm", unit: "×", decimals: 1 },
  { key: "pb", testID: "s06-active-pb-chip", label: "P/B", minK: "minPbRatio", maxK: "maxPbRatio", unit: "×", decimals: 1 },
  { key: "mcap", testID: "s06-active-mcap-chip", label: "Vốn hóa", minK: "minMarketCapBnVnd", maxK: "maxMarketCapBnVnd", unit: " tỷ" },
];

function formatRangeChip(label: string, min: number | null, max: number | null, unit = "", decimals = 0): string | null {
  if (min === null && max === null) return null;
  const fmt = (v: number) => `${decimals > 0 ? formatNumberVi(v, decimals) : formatIntegerVi(v)}${unit}`;
  if (min !== null && max !== null) return min === max ? `${label} = ${fmt(min)}` : `${label} ${fmt(min)}–${fmt(max)}`;
  return min !== null ? `${label} ≥ ${fmt(min)}` : `${label} ≤ ${fmt(max!)}`;
}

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
  const session = useOptionalSession();

  const filterSheetRef = useRef<ContinuitySheetRef | null>(null);
  const presetsSheetRef = useRef<ContinuitySheetRef | null>(null);
  const sortSheetRef = useRef<ContinuitySheetRef | null>(null);

  const [viewMode, setViewMode] = useState<ScreenerViewMode>("cards");
  const [tableColGroup, setTableColGroup] = useState<ScreenerTableColumnGroup>("risk");
  const [selectedTickers, setSelectedTickers] = useState<string[]>([]);
  const [exportingFormat, setExportingFormat] = useState<"csv" | "xlsx" | null>(null);

  const resolvedRouteParams = useMemo<string | null | ScreenerRouteFilterParams>(
    () => (initialRouteFilters ? { ...initialRouteFilters, sector: initialRouteFilters.sector ?? initialSector } : initialSector),
    [initialRouteFilters, initialSector],
  );

  const { filters, setSearchQuery, applyFilters, resetFilters, clearSector, setSort } =
    useScreenerFilters(resolvedRouteParams, onClearSectorParam, onClearRouteParams);

  const [searchDraft, setSearchDraft] = useState<string>(filters.q);
  const lastCommittedSearchRef = useRef<string>(filters.q);
  const searchDebounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clearPendingSearchDebounce = useCallback(() => {
    if (searchDebounceRef.current !== null) {
      clearTimeout(searchDebounceRef.current);
      searchDebounceRef.current = null;
    }
  }, []);

  useEffect(() => {
    if (filters.q !== lastCommittedSearchRef.current) {
      clearPendingSearchDebounce();
      lastCommittedSearchRef.current = filters.q;
      setSearchDraft(filters.q);
    }
  }, [clearPendingSearchDebounce, filters.q]);

  useEffect(() => {
    const clamped = searchDraft.slice(0, SCREENER_SEARCH_MAX_LENGTH);
    if (clamped === lastCommittedSearchRef.current) return;
    clearPendingSearchDebounce();
    searchDebounceRef.current = setTimeout(() => {
      searchDebounceRef.current = null;
      lastCommittedSearchRef.current = clamped;
      setSearchQuery(clamped);
    }, SCREENER_SEARCH_DEBOUNCE_MS);
    return clearPendingSearchDebounce;
  }, [clearPendingSearchDebounce, searchDraft, setSearchQuery]);

  const handleClearSearch = useCallback(() => {
    clearPendingSearchDebounce();
    lastCommittedSearchRef.current = "";
    setSearchDraft("");
    setSearchQuery("");
  }, [clearPendingSearchDebounce, setSearchQuery]);

  const handleResetFilters = useCallback(() => {
    clearPendingSearchDebounce();
    lastCommittedSearchRef.current = "";
    setSearchDraft("");
    resetFilters();
  }, [clearPendingSearchDebounce, resetFilters]);

  const patchFilters = useCallback(
    (patch: Partial<ScreenerFiltersState>) => applyFilters({ ...filters, ...patch }),
    [applyFilters, filters],
  );

  const metaQuery = useMetaPeriodsQuery();
  const screenerQuery = useInfiniteScreenerQuery({ scope, periodType, periodEndDate, filters });

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone ? spacing.semantic.gutterCompact375 : spacing.semantic.gutterStandard390;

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
  const activeFilterCount = useMemo(() => countActiveScreenerFilters(filters), [filters]);

  const activeSectorLabel = useMemo(() => {
    if (!filters.icbCodeLevel2) return null;
    const match = metaQuery.data?.sectors_level2.find((sec) => sec.icb_code_level2 === filters.icbCodeLevel2);
    return match ? sanitizeTextVi(match.icb_name_level2, filters.icbCodeLevel2) : filters.icbCodeLevel2;
  }, [filters.icbCodeLevel2, metaQuery.data?.sectors_level2]);

  const activeFilterChips = useMemo<readonly ActiveFilterChipItem[]>(() => {
    const chips: ActiveFilterChipItem[] = [];
    if (activeSectorLabel) {
      chips.push({ key: "sector", testID: "s06-active-sector-chip", label: `Ngành: ${activeSectorLabel}`, onRemove: clearSector });
    }
    if (filters.exchange) {
      chips.push({ key: "exchange", testID: "s06-active-exchange-chip", label: filters.exchange, onRemove: () => patchFilters({ exchange: null }) });
    }
    if (filters.riskTiers.length > 0) {
      chips.push({ key: "riskTiers", testID: "s06-active-risk-chip", label: filters.riskTiers.join("–"), onRemove: () => patchFilters({ riskTiers: [] }) });
    }
    if (filters.altmanZone) {
      chips.push({ key: "altman", testID: "s06-active-altman-chip", label: ALTMAN_CHIP_LABELS[filters.altmanZone] ?? filters.altmanZone, onRemove: () => patchFilters({ altmanZone: null }) });
    }
    if (filters.beneishFlag) {
      chips.push({ key: "beneish", testID: "s06-active-beneish-chip", label: BENEISH_CHIP_LABELS[filters.beneishFlag] ?? filters.beneishFlag, onRemove: () => patchFilters({ beneishFlag: null }) });
    }
    if (filters.minFScore !== null) {
      chips.push({ key: "fscore", testID: "s06-active-fscore-chip", label: `F ≥ ${filters.minFScore}/9`, onRemove: () => patchFilters({ minFScore: null }) });
    }
    if (filters.anomalyFlag !== null) {
      chips.push({ key: "anomaly", testID: "s06-active-anomaly-chip", label: filters.anomalyFlag ? "Ngoại lai" : "Bình thường", onRemove: () => patchFilters({ anomalyFlag: null }) });
    }
    if (filters.clusterId !== null) {
      chips.push({ key: "cluster", testID: "s06-active-cluster-chip", label: `Cụm #${filters.clusterId}`, onRemove: () => patchFilters({ clusterId: null }) });
    }
    for (const spec of RANGE_CHIP_SPECS) {
      const label = formatRangeChip(spec.label, filters[spec.minK] as number | null, filters[spec.maxK] as number | null, spec.unit, spec.decimals);
      if (label) {
        chips.push({
          key: spec.key,
          testID: spec.testID,
          label,
          onRemove: () => patchFilters({ [spec.minK]: null, [spec.maxK]: null } as Partial<ScreenerFiltersState>),
        });
      }
    }
    return chips;
  }, [activeSectorLabel, clearSector, filters, patchFilters]);

  const currentSortMeta = useMemo(
    () => SCREENER_SORT_OPTIONS.find((opt) => opt.key === filters.sortBy) ?? SCREENER_SORT_OPTIONS[0],
    [filters.sortBy],
  );
  const tableColumns = useMemo(() => getScreenerTableColumnsForGroup(tableColGroup), [tableColGroup]);

  const handleOpenCompany = useCallback(
    (ticker: string) => {
      const cleaned = ticker.trim().toUpperCase();
      if (!cleaned) return;
      setLastTicker(cleaned);
      router.push(`/companies/${encodeURIComponent(cleaned)}` as Href);
    },
    [router, setLastTicker],
  );

  const selectedTickersRef = useRef<string[]>(selectedTickers);
  useEffect(() => {
    selectedTickersRef.current = selectedTickers;
  }, [selectedTickers]);

  const handleToggleCompare = useCallback(
    (ticker: string) => {
      const normalized = ticker.trim().toUpperCase();
      if (!normalized) return;
      const current = selectedTickersRef.current;
      if (current.includes(normalized)) {
        void triggerFilterToggleHaptic();
        const next = current.filter((t) => t !== normalized);
        selectedTickersRef.current = next;
        setSelectedTickers(next);
        return;
      }
      if (current.length >= MAX_COMPARE_TICKERS) {
        void triggerErrorHaptic();
        showToast(`Chỉ chọn tối đa ${MAX_COMPARE_TICKERS} doanh nghiệp để so sánh.`, "info");
        return;
      }
      void triggerFilterToggleHaptic();
      const next = [...current, normalized];
      selectedTickersRef.current = next;
      setSelectedTickers(next);
    },
    [showToast],
  );

  const handleOpenCompare = useCallback(() => {
    if (selectedTickers.length < MIN_COMPARE_TICKERS) return;
    void triggerPrimaryActionHaptic();
    router.push(`/compare?tickers=${selectedTickers.map((t) => encodeURIComponent(t)).join(",")}` as Href);
  }, [router, selectedTickers]);

  const handleLoadMore = useCallback(() => {
    if (screenerQuery.hasNextPage && !screenerQuery.isFetchingNextPage) {
      void screenerQuery.fetchNextPage();
    }
  }, [screenerQuery]);

  const formatExportErrorMessageVi = useCallback((err: unknown): string => {
    if (err instanceof ApiError) {
      if (err.status === 401) {
        return "Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Vui lòng đăng nhập lại để xuất Excel.";
      }
      if (err.status === 429) {
        return err.retryAfterSec
          ? `Bạn đã gửi quá nhiều yêu cầu xuất dữ liệu (vượt hạn mức). Vui lòng thử lại sau ${err.retryAfterSec} giây.`
          : "Bạn đã gửi quá nhiều yêu cầu xuất dữ liệu (vượt hạn mức). Vui lòng thử lại sau.";
      }
      if (err.status === 503) {
        return "Hệ thống xuất báo cáo hiện tạm thời bận. Vui lòng thử lại sau giây lát.";
      }
      return err.message;
    }
    return sanitizeClientError(err instanceof Error ? err.message : "", 0);
  }, []);

  const handleExportCsv = useCallback(async () => {
    if (exportingFormat !== null) return;
    setExportingFormat("csv");
    try {
      const exportParams = buildScreenerQueryParams({
        scope,
        periodType,
        periodEndDate,
        filters,
      });
      await downloadBinaryExportFile({
        apiPath: buildScreenerCsvExportPath(exportParams),
        acceptMimeType: CSV_MIME_TYPE,
        uti: CSV_UTI,
        fallbackFilename: "finintel-screener.csv",
        dialogTitle: "Xuất danh sách sàng lọc (CSV)",
      });
      void triggerPrimaryActionHaptic();
      showToast("Đã xuất danh sách sàng lọc (CSV).", "success");
    } catch (err) {
      void triggerErrorHaptic();
      showToast(formatExportErrorMessageVi(err), "error");
    } finally {
      setExportingFormat(null);
    }
  }, [exportingFormat, filters, formatExportErrorMessageVi, periodEndDate, periodType, scope, showToast]);

  const handleExportXlsx = useCallback(async () => {
    if (exportingFormat !== null) return;
    if (!session || session.status !== "authenticated") {
      void triggerFilterToggleHaptic();
      showToast("Vui lòng đăng nhập để xuất bảng tính Excel (.xlsx).", "info");
      return;
    }
    setExportingFormat("xlsx");
    try {
      const exportParams = buildScreenerQueryParams({
        scope,
        periodType,
        periodEndDate,
        filters,
      });
      await downloadBinaryExportFile({
        apiPath: buildScreenerXlsxExportPath(exportParams),
        acceptMimeType: XLSX_MIME_TYPE,
        uti: XLSX_UTI,
        fallbackFilename: "finintel-screener.xlsx",
        dialogTitle: "Xuất bảng tính sàng lọc (Excel)",
      });
      void triggerPrimaryActionHaptic();
      showToast("Đã xuất bảng tính sàng lọc (.xlsx).", "success");
    } catch (err) {
      void triggerErrorHaptic();
      showToast(formatExportErrorMessageVi(err), "error");
    } finally {
      setExportingFormat(null);
    }
  }, [exportingFormat, filters, formatExportErrorMessageVi, periodEndDate, periodType, scope, session, showToast]);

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
    [bottomSpacer, handleLoadMore, items.length, screenerQuery.hasNextPage, screenerQuery.isFetchNextPageError, screenerQuery.isFetchingNextPage, totalCount],
  );

  const cardsListFooter = useMemo(() => <View style={{ paddingHorizontal: gutter }}>{listFooter}</View>, [gutter, listFooter]);

  const renderCardItem = useCallback(
    ({ item }: { item: ScreenerItem }) => (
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
          compareSelected={selectedTickers.includes(item.ticker)}
          compareDisabled={false}
          onToggleCompare={() => handleToggleCompare(item.ticker)}
          onPress={() => handleOpenCompany(item.ticker)}
        />
      </View>
    ),
    [gutter, handleOpenCompany, handleToggleCompare, selectedTickers, spacing],
  );

  const maxCellScale = typography.numericRules.dynamicType.tableCellMaxScale;

  const renderPinnedTableCell = useCallback(
    (row: ScreenerItem) => (
      <View style={{ gap: 2 }}>
        <View style={styles.pinnedTopRow}>
          <Text numberOfLines={1} maxFontSizeMultiplier={maxCellScale} style={[TABULAR_NUMS_STYLE, typography.scale.cardTitle, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontWeight: "700" }]}>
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
    [colors.ink.primary, colors.ink.subtle, maxCellScale, typography.fontFamily.monoPrimary, typography.fontFamily.sansPrimary, typography.scale.cardTitle],
  );

  const periodLabel = formatPeriodLabelVi(periodEndDate, periodType);
  const scopeLabel = STATEMENT_SCOPE_LABELS[scope];
  const isInitialLoading = screenerQuery.isLoading && items.length === 0;
  const isInitialError = screenerQuery.isError && items.length === 0;
  const isInitialPaused = !isInitialError && items.length === 0 && screenerQuery.fetchStatus === "paused";

  return (
    <View testID="s06-screener-screen" style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar variant="root" />

      <View
        style={[
          styles.stickyHeader,
          { paddingHorizontal: gutter, paddingTop: spacing[2], paddingBottom: spacing[2], gap: spacing[2], backgroundColor: colors.surface.canvas, borderBottomColor: colors.border.default },
        ]}
      >
        <View style={[styles.searchFilterRow, { gap: spacing["1_5"] }]}>
          <View style={[styles.searchBox, { backgroundColor: colors.surface.surface, borderColor: colors.border.strong, borderRadius: radius.md, paddingHorizontal: spacing[2], gap: spacing["1_5"] }]}>
            <SearchIcon size={15} color={colors.ink.subtle} />
            <TextInput
              testID="s06-search-input"
              value={searchDraft}
              onChangeText={setSearchDraft}
              maxLength={SCREENER_SEARCH_MAX_LENGTH}
              placeholder="Mã CK / tên DN..."
              placeholderTextColor={colors.ink.subtle}
              autoCapitalize="characters"
              autoCorrect={false}
              returnKeyType="search"
              accessibilityLabel="Tìm kiếm doanh nghiệp trong bộ lọc"
              style={[styles.searchInput, typography.scale.bodyCompact, { color: colors.ink.primary }]}
            />
            {searchDraft.length > 0 ? (
              <Pressable
                testID="s06-search-clear-btn"
                onPress={handleClearSearch}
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
            onPress={() => {
              void triggerFilterToggleHaptic();
              filterSheetRef.current?.present();
            }}
            accessibilityRole="button"
            accessibilityLabel={`Mở bộ lọc đa tiêu chí${activeFilterCount > 0 ? `, đang bật ${activeFilterCount} tiêu chí` : ""}`}
            style={({ pressed }) => [
              styles.compactToolBtn,
              {
                backgroundColor: activeFilterCount > 0 ? colors.brand.accentSoft : pressed ? colors.surface.surfaceHover : colors.surface.surface,
                borderColor: activeFilterCount > 0 ? colors.brand.accentInk : colors.border.strong,
                borderRadius: radius.md,
                paddingHorizontal: spacing["2_5"],
                gap: spacing[1],
              },
            ]}
          >
            <SlidersIcon size={15} color={activeFilterCount > 0 ? colors.brand.accentInk : colors.ink.primary} />
            <Text style={[typography.scale.caption, { color: activeFilterCount > 0 ? colors.brand.accentInk : colors.ink.primary, fontWeight: "700" }]}>
              {activeFilterCount > 0 ? `Lọc (${activeFilterCount})` : "Lọc"}
            </Text>
          </Pressable>

          <Pressable
            testID="s06-presets-btn"
            onPress={() => {
              void triggerFilterToggleHaptic();
              presetsSheetRef.current?.present();
            }}
            accessibilityRole="button"
            accessibilityLabel="Mở bộ lọc mẫu và bộ lọc đã lưu"
            style={({ pressed }) => [
              styles.compactToolBtn,
              { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface, borderColor: colors.border.strong, borderRadius: radius.md, paddingHorizontal: spacing["2_5"] },
            ]}
          >
            <Text style={[typography.scale.caption, { color: colors.ink.primary, fontWeight: "600" }]}>Mẫu</Text>
          </Pressable>
        </View>

        <View style={[styles.controlRow, { gap: spacing[2] }]}>
          <SegmentedTabs testID="s06-view-tabs" options={VIEW_MODE_OPTIONS} value={viewMode} onChange={setViewMode} style={styles.viewTabsFlex} />
          <Pressable
            testID="s06-sort-picker-btn"
            onPress={() => {
              void triggerFilterToggleHaptic();
              sortSheetRef.current?.present();
            }}
            accessibilityRole="button"
            accessibilityLabel={`Chọn tiêu chí sắp xếp, đang sắp xếp theo ${currentSortMeta.label}`}
            style={({ pressed }) => [
              styles.sortTriggerBtn,
              { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface, borderColor: colors.border.strong, borderRadius: radius.md, paddingHorizontal: spacing[2], gap: 3 },
            ]}
          >
            <Text numberOfLines={1} style={[typography.scale.caption, { color: colors.brand.accentInk, fontWeight: "700", maxWidth: 92 }]}>
              {`${currentSortMeta.shortLabel} ${filters.sortDir === "asc" ? "↑" : "↓"}`}
            </Text>
            <ChevronDownIcon size={13} color={colors.ink.subtle} />
          </Pressable>
        </View>

        <View style={[styles.summaryExportRow, { gap: spacing[2] }]}>
          <Text numberOfLines={1} style={[typography.scale.caption, styles.flexOne, { color: colors.ink.muted }]}>
            {`${scopeLabel} · ${periodLabel} · ${formatIntegerVi(totalCount)} kết quả`}
          </Text>
          <View style={[styles.exportBtnGroup, { gap: spacing["1_5"] }]}>
            <Pressable
              testID="s06-export-csv-btn"
              disabled={exportingFormat !== null}
              onPress={() => {
                void handleExportCsv();
              }}
              accessibilityRole="button"
              accessibilityLabel="Xuất danh sách sàng lọc ra tệp CSV"
              style={({ pressed }) => [
                styles.exportMiniBtn,
                {
                  backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
                  borderColor: colors.border.strong,
                  borderRadius: radius.pill,
                  paddingHorizontal: spacing[2],
                },
              ]}
            >
              <Text style={[typography.scale.caption, { color: colors.ink.primary, fontWeight: "700" }]}>
                {exportingFormat === "csv" ? "CSV…" : "CSV"}
              </Text>
            </Pressable>
            <Pressable
              testID="s06-export-xlsx-btn"
              disabled={exportingFormat !== null}
              onPress={() => {
                void handleExportXlsx();
              }}
              accessibilityRole="button"
              accessibilityLabel="Xuất danh sách sàng lọc ra bảng tính Excel XLSX"
              style={({ pressed }) => [
                styles.exportMiniBtn,
                {
                  backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
                  borderColor: colors.border.strong,
                  borderRadius: radius.pill,
                  paddingHorizontal: spacing[2],
                },
              ]}
            >
              <Text style={[typography.scale.caption, { color: colors.brand.accentInk, fontWeight: "700" }]}>
                {exportingFormat === "xlsx" ? "XLSX…" : "XLSX"}
              </Text>
            </Pressable>
          </View>
        </View>

        {activeFilterChips.length > 0 ? (
          <ScrollView horizontal keyboardShouldPersistTaps="handled" showsHorizontalScrollIndicator={false} contentContainerStyle={[styles.activeChipsRow, { gap: spacing["1_5"] }]}>
            {activeFilterChips.map((chip) => (
              <Pressable
                key={chip.key}
                testID={chip.testID}
                onPress={() => {
                  void triggerFilterToggleHaptic();
                  chip.onRemove();
                }}
                accessibilityRole="button"
                accessibilityLabel={`Xóa bộ lọc ${chip.label}`}
                style={[styles.activeChip, { backgroundColor: colors.brand.accentSoft, borderColor: colors.brand.accentInk, borderRadius: radius.pill, paddingHorizontal: spacing[2], gap: spacing[1] }]}
              >
                <Text style={[typography.scale.caption, { color: colors.brand.accentInk, fontWeight: "600" }]}>
                  {chip.label}
                </Text>
                <CloseIcon size={11} color={colors.brand.accentInk} />
              </Pressable>
            ))}

            <Pressable
              testID="s06-reset-all-chip"
              onPress={handleResetFilters}
              accessibilityRole="button"
              accessibilityLabel="Xóa tất cả bộ lọc"
              style={[styles.activeChip, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.strong, borderRadius: radius.pill, paddingHorizontal: spacing[2] }]}
            >
              <Text style={[typography.scale.caption, { color: colors.ink.muted, fontWeight: "600" }]}>Đặt lại</Text>
            </Pressable>
          </ScrollView>
        ) : null}
      </View>

      {isInitialLoading ? (
        <ScreenerLoadingSkeleton gutter={gutter} />
      ) : isInitialError ? (
        <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[4] }}>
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
        <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[4] }}>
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
        <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[4] }}>
          <EmptyState
            testID="s06-empty-state"
            title="Không tìm thấy doanh nghiệp phù hợp"
            description="Thử nới lỏng khoảng chỉ số hoặc xóa bớt tiêu chí lọc để mở rộng danh sách."
            actionLabel="Đặt lại bộ lọc"
            onAction={handleResetFilters}
          />
          <LegalFooter />
        </ScrollView>
      ) : viewMode === "cards" ? (
        <FlashList
          testID="s06-cards-list"
          data={items}
          keyExtractor={keyExtractor}
          renderItem={renderCardItem}
          extraData={selectedTickers}
          contentContainerStyle={{ paddingTop: spacing[2] }}
          onEndReached={handleLoadMore}
          onEndReachedThreshold={0.4}
          ListFooterComponent={cardsListFooter}
        />
      ) : viewMode === "table" ? (
        <View style={[styles.flexOne, { paddingHorizontal: gutter, paddingTop: spacing[2], gap: spacing[2] }]}>
          <ScrollablePillTabs
            testID="s06-table-col-group-tabs"
            options={SCREENER_TABLE_COLUMN_GROUP_OPTIONS}
            value={tableColGroup}
            onChange={setTableColGroup}
          />
          <PinnedDataTable
            testID="s06-pinned-table"
            data={items}
            keyExtractor={keyExtractor}
            pinnedColumnHeader="Mã / Rủi ro"
            renderPinnedCell={renderPinnedTableCell}
            getRowTitle={(row) => `${row.ticker} · ${sanitizeTextVi(row.company_name_vn, row.ticker)}`}
            getRowSubtitle={(row) => [row.exchange, sanitizeTextVi(row.icb_name_level2, "")].filter(Boolean).join(" · ") || null}
            columns={tableColumns}
            sortBy={filters.sortBy}
            sortDir={filters.sortDir}
            onSortChange={(colKey) => setSort(colKey as ScreenerSortBy)}
            onRowPress={(row) => handleOpenCompany(row.ticker)}
            onEndReached={handleLoadMore}
            ListFooterComponent={listFooter}
          />
        </View>
      ) : (
        <ScrollView testID="s06-scatter-scroll" keyboardShouldPersistTaps="handled" style={styles.flexOne} contentContainerStyle={{ paddingHorizontal: gutter, paddingTop: spacing[2], gap: spacing[3] }}>
          <ScreenerScatterSkia testID="s06-scatter-chart" items={items} onSelectTicker={handleOpenCompany} />
          {listFooter}
        </ScrollView>
      )}

      {showCompareBar ? (
        <ScreenerCompareBar selectedTickers={selectedTickers} gutter={gutter} onClear={() => setSelectedTickers([])} onCompare={handleOpenCompare} />
      ) : null}

      <ScreenerFilterSheet sheetRef={filterSheetRef} filters={filters} onApply={applyFilters} onReset={handleResetFilters} />
      <ScreenerPresetsSheet sheetRef={presetsSheetRef} currentFilters={filters} onApplyFilters={applyFilters} onFeedback={(msg, tone) => showToast(msg, tone)} />
      <ScreenerSortSheet sheetRef={sortSheetRef} sortBy={filters.sortBy} sortDir={filters.sortDir} onSelectSort={setSort} />
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1 },
  stickyHeader: { borderBottomWidth: StyleSheet.hairlineWidth },
  searchFilterRow: { flexDirection: "row", alignItems: "center" },
  searchBox: { flex: 1, minHeight: 42, borderWidth: 1, borderCurve: "continuous", flexDirection: "row", alignItems: "center" },
  searchInput: { flex: 1, minWidth: 0, minHeight: 38 },
  clearSearchBtn: { minWidth: 28, minHeight: 28, alignItems: "center", justifyContent: "center" },
  compactToolBtn: { minHeight: 42, minWidth: 44, borderWidth: 1, borderCurve: "continuous", flexDirection: "row", alignItems: "center", justifyContent: "center" },
  controlRow: { flexDirection: "row", alignItems: "center" },
  summaryExportRow: { flexDirection: "row", alignItems: "center" },
  exportBtnGroup: { flexDirection: "row", alignItems: "center" },
  exportMiniBtn: { minHeight: 28, borderWidth: 1, flexDirection: "row", alignItems: "center", justifyContent: "center" },
  viewTabsFlex: { flex: 1 },
  sortTriggerBtn: { minHeight: 42, borderWidth: 1, borderCurve: "continuous", flexDirection: "row", alignItems: "center", justifyContent: "center" },
  activeChipsRow: { flexDirection: "row", alignItems: "center" },
  activeChip: { minHeight: 30, flexDirection: "row", alignItems: "center", borderWidth: 1 },
  pinnedTopRow: { flexDirection: "row", alignItems: "center", gap: 4 },
});
