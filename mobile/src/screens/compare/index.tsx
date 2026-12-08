import React, { useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import {
  Platform,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { isValidCompanyTicker, normalizeCompanyTicker } from "@/api/queries/company";
import { useIssuerSearchQuery } from "@/api/queries/meta-and-issuers";
import {
  MAX_COMPARE_TICKERS,
  MIN_COMPARE_TICKERS,
  parseCompareTickers,
  useCompareCompaniesQueries,
  useCompareSuggestedPeers,
} from "@/api/queries/pro-analytics";
import { isTt99BridgeActive, sanitizeTextVi } from "@/compliance/legal";
import {
  Button,
  ContinuitySheet,
  ContinuitySheetScrollView,
  ContinuityTopBar,
  ErrorRetry,
  LegalFooter,
  SegmentedTabs,
  SkeletonShimmer,
  TT99WarningBanner,
  useToast,
  type ContinuitySheetRef,
  type TabOption,
} from "@/components";
import { ComparePillarsBarSvg } from "@/components/charts/compare-pillars-bar-svg";
import { CompareTrendSvg } from "@/components/charts/compare-trend-svg";
import {
  PentagonRadarSvg,
  computePentagonPillarScores,
  type RadarSeries,
} from "@/components/charts/pentagon-radar-svg";
import { STATEMENT_SCOPE_LABELS, useGlobalContext } from "@/context/global-context";
import { isExcludedCorporateEntity } from "@/screens/company/company-dossier-utils";
import { useTheme } from "@/theme/theme-context";
import { formatPeriodLabelVi } from "@/utils/format-vn";
import { triggerFilterToggleHaptic, triggerPrimaryActionHaptic } from "@/utils/haptics";
import {
  CompareMatrixSection,
  CompareMetricDetailBody,
  CompareSelectionCard,
  ExcludedIssuersNotice,
  buildCompareMatrixRows,
  type CompareCategoryTab,
  type CompareMatrixMode,
  type CompareMatrixRow,
} from "./compare-parts";

export interface CompareScreenProps {
  readonly initialTickersParam?: string | readonly string[] | null;
  readonly onTickersParamChange?: (tickers: readonly string[]) => void;
}

type CompareChartTab = "trend" | "pillars" | "radar";

const COMPARE_SEARCH_DEBOUNCE_MS = 200;
const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };
const QUICK_START_TICKERS = ["HPG", "FPT", "VNM"] as const;

const CHART_TABS: readonly TabOption<CompareChartTab>[] = [
  { key: "trend", label: "Xu hướng 12 kỳ", testID: "s19-chart-tab-trend" },
  { key: "pillars", label: "5 Trụ cột", testID: "s19-chart-tab-pillars" },
  { key: "radar", label: "Radar", testID: "s19-chart-tab-radar" },
];

export function CompareScreen({
  initialTickersParam,
  onTickersParamChange,
}: CompareScreenProps): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const ctx = useGlobalContext();

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const seriesColors = useMemo<readonly string[]>(
    () => [
      colors.brand.accentInk,
      colors.market.up,
      colors.quintile.q2,
      colors.risk.high,
      colors.risk.mid,
    ],
    [colors],
  );

  const [selectedTickers, setSelectedTickers] = useState<string[]>(() =>
    parseCompareTickers(initialTickersParam),
  );
  const [tickerInput, setTickerInput] = useState<string>("");
  const [debouncedTickerInput, setDebouncedTickerInput] = useState<string>("");
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [chartTab, setChartTab] = useState<CompareChartTab>("trend");
  const [categoryTab, setCategoryTab] = useState<CompareCategoryTab>("all");
  const [matrixMode, setMatrixMode] = useState<CompareMatrixMode>("VALUE");
  const [activeMetricRow, setActiveMetricRow] = useState<CompareMatrixRow | null>(null);
  const detailSheetRef = useRef<ContinuitySheetRef | null>(null);

  useEffect(() => {
    const trimmed = tickerInput.trim();
    const timer = setTimeout(
      () => setDebouncedTickerInput(trimmed),
      trimmed ? COMPARE_SEARCH_DEBOUNCE_MS : 0,
    );
    return () => clearTimeout(timer);
  }, [tickerInput]);

  const paramKey: string = Array.isArray(initialTickersParam)
    ? initialTickersParam.join(",")
    : String(initialTickersParam ?? "");
  const [prevParamKey, setPrevParamKey] = useState<string>(paramKey);

  if (initialTickersParam !== undefined && prevParamKey !== paramKey) {
    setPrevParamKey(paramKey);
    const parsed = parseCompareTickers(initialTickersParam);
    setSelectedTickers((curr) =>
      curr.length === parsed.length && curr.every((item, idx) => item === parsed[idx])
        ? curr
        : parsed,
    );
  }

  const syncTickers = useCallback(
    (next: string[]) => {
      setSelectedTickers(next);
      onTickersParamChange?.(next);
    },
    [onTickersParamChange],
  );

  const handleAddTicker = useCallback(
    (raw: string) => {
      const normalized = normalizeCompanyTicker(raw);
      if (!normalized) return;
      if (!isValidCompanyTicker(normalized)) {
        showToast("Mã chứng khoán không hợp lệ (chỉ gồm 1–10 ký tự chữ/số).", "error");
        return;
      }
      if (selectedTickers.includes(normalized)) {
        showToast(`Mã ${normalized} đã có trong danh sách so sánh.`, "info");
        setTickerInput("");
        return;
      }
      if (selectedTickers.length >= MAX_COMPARE_TICKERS) {
        showToast(`Chỉ chọn tối đa ${MAX_COMPARE_TICKERS} doanh nghiệp để so sánh.`, "info");
        return;
      }
      void triggerFilterToggleHaptic();
      setTickerInput("");
      syncTickers([...selectedTickers, normalized]);
    },
    [selectedTickers, showToast, syncTickers],
  );

  const handleRemoveTicker = useCallback(
    (ticker: string) => {
      void triggerFilterToggleHaptic();
      syncTickers(selectedTickers.filter((item) => item !== ticker));
    },
    [selectedTickers, syncTickers],
  );

  const compareData = useCompareCompaniesQueries(selectedTickers);
  const primaryEntry = compareData.entries[0];
  const primaryProfile = primaryEntry?.profileQuery.data;
  const isPrimaryEligible =
    Boolean(primaryProfile) && !isExcludedCorporateEntity(primaryEntry.ticker, primaryProfile);
  const suggestedPeersQuery = useCompareSuggestedPeers(selectedTickers[0], {
    enabled: isPrimaryEligible,
  });
  const issuerSearchQuery = useIssuerSearchQuery(debouncedTickerInput, {
    enabled: debouncedTickerInput.length > 0,
  });

  const handleAutoFillPeers = useCallback(() => {
    const primary = selectedTickers[0];
    const peers = suggestedPeersQuery.data?.peers ?? [];
    if (!primary || peers.length === 0) return;
    const next = Array.from(new Set([primary, ...peers.map((p) => p.ticker)])).slice(
      0,
      MAX_COMPARE_TICKERS,
    );
    void triggerPrimaryActionHaptic();
    syncTickers(next);
    showToast(`Đã chọn ${next.length - 1} đối thủ cùng ngành với ${primary}.`, "success");
  }, [selectedTickers, showToast, suggestedPeersQuery.data?.peers, syncTickers]);

  const handleQuickStartCompare = useCallback(() => {
    void triggerPrimaryActionHaptic();
    syncTickers([...QUICK_START_TICKERS]);
  }, [syncTickers]);

  const handlePullRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      await compareData.refetchAll();
    } finally {
      setRefreshing(false);
    }
  }, [compareData]);

  const excludedTickers = useMemo(
    () =>
      compareData.entries
        .filter((entry) => isExcludedCorporateEntity(entry.ticker, entry.profileQuery.data))
        .map((entry) => entry.ticker),
    [compareData.entries],
  );

  const tt99BridgeActive = useMemo(() => {
    const periods = compareData.entries
      .map((entry) => entry.profileQuery.data?.latest_taxonomy_version)
      .filter((v): v is string => typeof v === "string" && v.trim().length > 0)
      .map((taxonomy_version) => ({ taxonomy_version }));
    const hasMixedFlag = compareData.entries.some(
      (entry) => entry.profileQuery.data?.latest_quality_status === "MIXED_TAXONOMY",
    );
    return isTt99BridgeActive(periods, undefined, hasMixedFlag ? "MIXED_TAXONOMY" : null);
  }, [compareData.entries]);

  const pillarCompanies = useMemo(
    () =>
      compareData.entries
        .map((entry, idx) => ({ entry, color: seriesColors[idx % seriesColors.length] }))
        .filter(({ entry }) => !isExcludedCorporateEntity(entry.ticker, entry.profileQuery.data))
        .map(({ entry, color }) => ({
          ticker: entry.ticker,
          color,
          items: entry.summaryQuery.data?.items ?? [],
        })),
    [compareData.entries, seriesColors],
  );

  const radarSeries = useMemo<readonly RadarSeries[]>(() => {
    const list: RadarSeries[] = [];
    compareData.entries.forEach((entry, idx) => {
      if (isExcludedCorporateEntity(entry.ticker, entry.profileQuery.data)) return;
      const items = entry.summaryQuery.data?.items;
      if (!items || items.length === 0) return;
      const pillars = computePentagonPillarScores(items);
      list.push({
        id: entry.ticker,
        label: entry.ticker,
        color: seriesColors[idx % seriesColors.length],
        values: pillars.map((p) => p.score),
      });
    });
    return list;
  }, [compareData.entries, seriesColors]);

  const matrixRows = useMemo(
    () => buildCompareMatrixRows(compareData.entries),
    [compareData.entries],
  );

  const handleOpenMetricDetail = useCallback((row: CompareMatrixRow) => {
    void triggerFilterToggleHaptic();
    setActiveMetricRow(row);
    detailSheetRef.current?.present();
  }, []);

  const periodSubtitle = `${STATEMENT_SCOPE_LABELS[ctx.scope]} · ${formatPeriodLabelVi(
    ctx.periodEndDate,
    ctx.periodType,
  )}`;
  const hasEnoughTickers = selectedTickers.length >= MIN_COMPARE_TICKERS;
  const canAutoFillPeers =
    selectedTickers.length >= 1 && (suggestedPeersQuery.data?.peers.length ?? 0) > 0;

  return (
    <View testID="s19-compare-screen" style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar variant="push" title="So sánh Doanh nghiệp" subtitle={periodSubtitle} />

      <ScrollView
        style={styles.flexOne}
        contentInsetAdjustmentBehavior="automatic"
        keyboardShouldPersistTaps="handled"
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={() => {
              void handlePullRefresh();
            }}
            tintColor={colors.brand.accentInk}
          />
        }
        contentContainerStyle={{
          paddingHorizontal: gutter,
          paddingTop: spacing[3],
          paddingBottom: spacing[6] + (Platform.OS === "android" ? insets.bottom : 0),
          gap: spacing[3],
        }}
      >
        <CompareSelectionCard
          selectedTickers={selectedTickers}
          seriesColors={seriesColors}
          tickerInput={tickerInput}
          onChangeTickerInput={setTickerInput}
          onAddTicker={handleAddTicker}
          onRemoveTicker={handleRemoveTicker}
          onOpenCompany={(ticker) => {
            void triggerPrimaryActionHaptic();
            router.push(`/companies/${encodeURIComponent(ticker)}` as Href);
          }}
          onAutoFillPeers={handleAutoFillPeers}
          canAutoFillPeers={canAutoFillPeers}
          searchResults={issuerSearchQuery.data?.items ?? []}
          suggestedPeers={suggestedPeersQuery.data?.peers ?? []}
        />

        <TT99WarningBanner testID="s19-tt99-warning-banner" visible={tt99BridgeActive} />
        <ExcludedIssuersNotice excludedTickers={excludedTickers} />

        {!hasEnoughTickers ? (
          <View
            testID="s19-min-tickers-prompt"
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
            <View style={{ gap: spacing[1] }}>
              <Text
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.sectionTitle.fontSize,
                  fontWeight: "700",
                }}
              >
                Chọn tối thiểu 2 doanh nghiệp để so sánh
              </Text>
              <Text
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.bodyCompact.fontSize,
                  lineHeight: typography.scale.bodyCompact.lineHeight,
                }}
              >
                Thêm từ 2 đến 5 mã bằng thanh tìm kiếm phía trên, hoặc bắt đầu nhanh với bộ 3 doanh nghiệp đầu ngành.
              </Text>
            </View>
            <View style={{ gap: spacing[2] }}>
              <Button
                testID="s19-quick-compare-btn"
                title="So sánh nhanh: HPG, FPT, VNM"
                variant="primary"
                size="md"
                onPress={handleQuickStartCompare}
              />
              <Pressable
                onPress={() => router.push("/(tabs)/screener" as Href)}
                accessibilityRole="button"
                accessibilityLabel="Mở Bộ lọc Sàng lọc để chọn doanh nghiệp"
                style={({ pressed }) => [
                  styles.secondaryLinkBtn,
                  {
                    backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.md,
                  },
                ]}
              >
                <Text
                  style={{
                    color: colors.brand.accentInk,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.label.fontSize,
                    fontWeight: "600",
                  }}
                >
                  Mở Bộ lọc Sàng lọc
                </Text>
              </Pressable>
            </View>
          </View>
        ) : compareData.isInitialLoading ? (
          <View testID="s19-loading-skeleton" style={{ gap: spacing[3] }}>
            <SkeletonShimmer height={240} />
            <SkeletonShimmer height={320} />
          </View>
        ) : (
          <>
            {compareData.firstError ? (
              <ErrorRetry
                testID="s19-error-banner"
                title="Một số mã chưa tải đủ dữ liệu"
                message={sanitizeTextVi(
                  compareData.firstError.message,
                  "Không thể tải đầy đủ dữ liệu đối chiếu.",
                )}
                onRetry={() => {
                  void compareData.refetchAll();
                }}
              />
            ) : null}

            <View
              testID="s19-chart-card"
              style={[
                styles.card,
                {
                  backgroundColor: colors.surface.surface,
                  borderColor: colors.border.default,
                  borderRadius: radius.lg,
                  padding: spacing[3],
                  gap: spacing["2_5"],
                },
              ]}
            >
              <SegmentedTabs
                testID="s19-chart-mode-tabs"
                options={CHART_TABS}
                value={chartTab}
                onChange={setChartTab}
              />
              {chartTab === "trend" ? (
                <CompareTrendSvg
                  testID="s19-trend-chart"
                  entries={compareData.entries}
                  periodType={ctx.periodType}
                  periodEndDate={ctx.periodEndDate}
                  seriesColors={seriesColors}
                />
              ) : chartTab === "pillars" ? (
                <ComparePillarsBarSvg
                  testID="s19-pillars-chart"
                  companies={pillarCompanies}
                  seriesColors={seriesColors}
                />
              ) : (
                <PentagonRadarSvg
                  testID="s19-pentagon-radar"
                  series={radarSeries}
                  showBenchmarkMedian
                />
              )}
            </View>

            <CompareMatrixSection
              entries={compareData.entries}
              rows={matrixRows}
              seriesColors={seriesColors}
              periodEndDate={ctx.periodEndDate}
              category={categoryTab}
              onChangeCategory={setCategoryTab}
              mode={matrixMode}
              onChangeMode={setMatrixMode}
              onPressRow={handleOpenMetricDetail}
              onOpenCompany={(ticker) => {
                void triggerPrimaryActionHaptic();
                router.push(`/companies/${encodeURIComponent(ticker)}` as Href);
              }}
            />
          </>
        )}

        <LegalFooter showLaws />
      </ScrollView>

      <ContinuitySheet
        testID="s19-metric-detail-sheet"
        sheetRef={detailSheetRef}
        title={activeMetricRow?.label ?? "Chi tiết chỉ tiêu"}
        subtitle="Xu hướng lịch sử & bối cảnh phân vị ngành (P25 / Trung vị / P75)"
        snapPoints={["52%", "82%"]}
        initialSnapIndex={0}
      >
        <ContinuitySheetScrollView>
          {activeMetricRow ? (
            <CompareMetricDetailBody
              row={activeMetricRow}
              entries={compareData.entries}
              seriesColors={seriesColors}
              periodEndDate={ctx.periodEndDate}
            />
          ) : null}
        </ContinuitySheetScrollView>
      </ContinuitySheet>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  secondaryLinkBtn: {
    minHeight: 42,
    borderWidth: 1,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
});
