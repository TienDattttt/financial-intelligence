import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";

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
  ContinuityTopBar,
  EmptyState,
  ErrorRetry,
  LegalFooter,
  PinnedDataTable,
  SkeletonShimmer,
  TT99WarningBanner,
  useToast,
  type PinnedTableColumn,
} from "@/components";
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
  COMPARE_METRIC_ROWS,
  CompareSelectionCard,
  ExcludedIssuersNotice,
  formatCompareCellText,
  renderCompareCellNode,
  type CompareMetricRow,
} from "./compare-parts";

export interface CompareScreenProps {
  readonly initialTickersParam?: string | readonly string[] | null;
  readonly onTickersParamChange?: (tickers: readonly string[]) => void;
}

const COMPARE_COL_MIN_WIDTH = 116;

export function CompareScreen({
  initialTickersParam,
  onTickersParamChange,
}: CompareScreenProps): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const { colors, platform, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const ctx = useGlobalContext();

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const [selectedTickers, setSelectedTickers] = useState<string[]>(() =>
    parseCompareTickers(initialTickersParam),
  );
  const [tickerInput, setTickerInput] = useState<string>("");
  const [refreshing, setRefreshing] = useState<boolean>(false);

  const paramKey = Array.isArray(initialTickersParam)
    ? initialTickersParam.join(",")
    : (initialTickersParam ?? "");

  useEffect(() => {
    if (initialTickersParam === undefined) return;
    const parsed = parseCompareTickers(initialTickersParam);
    setSelectedTickers((curr) => {
      if (
        curr.length === parsed.length &&
        curr.every((item, idx) => item === parsed[idx])
      ) {
        return curr;
      }
      return parsed;
    });
  }, [initialTickersParam, paramKey]);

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
        showToast(
          `Chỉ chọn tối đa ${MAX_COMPARE_TICKERS} doanh nghiệp để so sánh.`,
          "info",
        );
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
    Boolean(primaryProfile) &&
    !isExcludedCorporateEntity(primaryEntry.ticker, primaryProfile);
  const suggestedPeersQuery = useCompareSuggestedPeers(selectedTickers[0], {
    enabled: isPrimaryEligible,
  });
  const issuerSearchQuery = useIssuerSearchQuery(tickerInput, {
    enabled: tickerInput.trim().length > 0,
  });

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
        .filter((entry) =>
          isExcludedCorporateEntity(entry.ticker, entry.profileQuery.data),
        )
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
    return isTt99BridgeActive(
      periods,
      undefined,
      hasMixedFlag ? "MIXED_TAXONOMY" : null,
    );
  }, [compareData.entries]);

  const radarSeries = useMemo<readonly RadarSeries[]>(() => {
    const list: RadarSeries[] = [];
    for (const entry of compareData.entries) {
      if (isExcludedCorporateEntity(entry.ticker, entry.profileQuery.data)) {
        continue;
      }
      const items = entry.summaryQuery.data?.items;
      if (!items || items.length === 0) continue;
      const pillars = computePentagonPillarScores(items);
      list.push({
        id: entry.ticker,
        label: entry.ticker,
        values: pillars.map((p) => p.score),
      });
    }
    return list;
  }, [compareData.entries]);

  const tableColumns = useMemo<readonly PinnedTableColumn<CompareMetricRow>[]>(
    () =>
      compareData.entries.map((entry) => ({
        key: entry.ticker,
        label: entry.ticker,
        minWidth: COMPARE_COL_MIN_WIDTH,
        align: "right",
        renderCell: (row) =>
          renderCompareCellNode(row.id, entry, ctx.periodEndDate),
        formatDetailValue: (row) =>
          formatCompareCellText(row.id, entry, ctx.periodEndDate),
      })),
    [compareData.entries, ctx.periodEndDate],
  );

  const maxCellScale = Math.min(
    1.35,
    typography.numericRules.dynamicType.tableCellMaxScale,
  );
  const periodSubtitle = `${STATEMENT_SCOPE_LABELS[ctx.scope]} · ${formatPeriodLabelVi(
    ctx.periodEndDate,
    ctx.periodType,
  )}`;
  const hasEnoughTickers = selectedTickers.length >= MIN_COMPARE_TICKERS;
  const tableHeight = COMPARE_METRIC_ROWS.length * 54 + 98;

  return (
    <View testID="s19-compare-screen" style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar
        variant="push"
        title="So sánh Doanh nghiệp"
        subtitle={periodSubtitle}
      />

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
          paddingBottom: spacing[6],
          gap: spacing[3],
        }}
      >
        <CompareSelectionCard
          selectedTickers={selectedTickers}
          tickerInput={tickerInput}
          onChangeTickerInput={setTickerInput}
          onAddTicker={handleAddTicker}
          onRemoveTicker={handleRemoveTicker}
          onOpenCompany={(ticker) => {
            void triggerPrimaryActionHaptic();
            router.push(`/companies/${encodeURIComponent(ticker)}` as Href);
          }}
          searchResults={issuerSearchQuery.data?.items ?? []}
          suggestedPeers={suggestedPeersQuery.data?.peers ?? []}
        />

        <TT99WarningBanner testID="s19-tt99-warning-banner" visible={tt99BridgeActive} />
        <ExcludedIssuersNotice excludedTickers={excludedTickers} />

        {!hasEnoughTickers ? (
          <EmptyState
            testID="s19-min-tickers-prompt"
            title="Chọn tối thiểu 2 doanh nghiệp để so sánh"
            description="Thêm ít nhất 2 và tối đa 5 mã doanh nghiệp bằng ô nhập mã hoặc gợi ý cùng ngành ở trên."
            actionLabel="Mở Bộ lọc Sàng lọc"
            onAction={() => router.push("/(tabs)/screener" as Href)}
          />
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
              style={[
                styles.card,
                {
                  backgroundColor: colors.surface.surface,
                  borderColor: colors.border.default,
                  borderRadius: radius.lg,
                  padding: spacing[3],
                  gap: spacing[2],
                },
              ]}
            >
              <Text
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.sectionTitle.fontSize,
                  fontWeight: "700",
                }}
              >
                Đối chiếu 5 trụ cột phân vị ngành
              </Text>
              <PentagonRadarSvg
                testID="s19-pentagon-radar"
                series={radarSeries}
                showBenchmarkMedian
              />
            </View>

            <View style={{ gap: spacing["1_5"] }}>
              <Text
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.sectionTitle.fontSize,
                  fontWeight: "700",
                }}
              >
                Bảng chỉ tiêu định lượng & mô hình
              </Text>
              <PinnedDataTable<CompareMetricRow>
                testID="s19-compare-table"
                data={COMPARE_METRIC_ROWS}
                keyExtractor={(row) => row.id}
                pinnedColumnHeader="Chỉ tiêu"
                columns={tableColumns}
                getRowTitle={(row) => row.label}
                getRowSubtitle={(row) => `Đơn vị tham chiếu: ${row.unitHint}`}
                renderPinnedCell={(row) => (
                  <View style={{ gap: 2 }}>
                    <Text
                      numberOfLines={2}
                      maxFontSizeMultiplier={maxCellScale}
                      style={{
                        color: colors.ink.primary,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.caption.fontSize,
                        lineHeight: typography.scale.caption.lineHeight,
                        fontWeight: "600",
                      }}
                    >
                      {row.label}
                    </Text>
                  </View>
                )}
                style={{ height: tableHeight }}
              />
            </View>
          </>
        )}

        <LegalFooter showLaws />
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
  },
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
