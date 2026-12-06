import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";

import {
  isHandoffFreshFromWeb,
  useDismissHandoff,
  useMarketChangesQuery,
  useMarketOverviewQuery,
  useSectorRiskSummaryQuery,
  useWorkspaceHandoffQuery,
  type MarketChangeItem,
  type WorkspaceHandoffResponse,
} from "@/api/queries/overview";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  AlertTriangleIcon,
  Button,
  ChevronRightIcon,
  ContinuityTopBar,
  DesktopHandoffBanner,
  EmptyState,
  ErrorRetry,
  KpiMetricTile,
  LegalFooter,
  RiskTierBadge,
  SegmentedTabs,
  SkeletonShimmer,
  type TabOption,
} from "@/components";
import { SectorHeatmapSvg } from "@/components/charts/sector-heatmap-svg";
import {
  STATEMENT_SCOPE_LABELS,
  useGlobalContext,
} from "@/context/global-context";
import { useOptionalOverlays } from "@/screens/overlays/overlay-provider";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatIntegerVi,
  formatPercentPointsVi,
  formatPercentVi,
  formatPeriodLabelVi,
} from "@/utils/format-vn";

type ChangesFilter = "all" | "deteriorated";

const CHANGES_FILTER_OPTIONS: readonly TabOption<ChangesFilter>[] = [
  { key: "all", label: "Tất cả", testID: "s05-changes-filter-all" },
  { key: "deteriorated", label: "Suy giảm", testID: "s05-changes-filter-deteriorated" },
];

function resolveHandoffRoute(handoff: WorkspaceHandoffResponse): string {
  const ticker = handoff.ticker?.trim().toUpperCase() ?? "";
  const tab = handoff.tab?.trim() ?? "";

  if (ticker) {
    const base = `/companies/${encodeURIComponent(ticker)}`;
    return tab ? `${base}?tab=${encodeURIComponent(tab)}` : base;
  }

  const rawRoute = handoff.route.trim();
  if (!rawRoute.startsWith("/") || rawRoute.startsWith("//") || rawRoute.includes("://")) {
    return "/";
  }
  if (rawRoute === "/screener" || rawRoute.startsWith("/screener?")) {
    return rawRoute.replace("/screener", "/(tabs)/screener");
  }
  if (rawRoute === "/watchlist" || rawRoute.startsWith("/watchlist?")) {
    return rawRoute.replace("/watchlist", "/(tabs)/watchlist");
  }
  return rawRoute;
}

function getHandoffRouteLabel(handoff: WorkspaceHandoffResponse): string {
  if (handoff.ticker) {
    return "Hồ sơ doanh nghiệp";
  }
  if (handoff.route.startsWith("/screener")) {
    return "Sàng lọc doanh nghiệp";
  }
  if (handoff.route.startsWith("/watchlist")) {
    return "Danh sách theo dõi";
  }
  if (handoff.route.startsWith("/stress-test")) {
    return "Mô phỏng kịch bản sốc";
  }
  if (handoff.route.startsWith("/compare")) {
    return "So sánh doanh nghiệp";
  }
  if (handoff.route.startsWith("/alerts")) {
    return "Hộp thư cảnh báo";
  }
  return "Phiên làm việc gần nhất";
}

function OverviewLoadingSkeleton({ gutter }: { readonly gutter: number }): React.ReactElement {
  const { spacing } = useTheme();

  return (
    <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[3] }}>
      <View style={{ gap: spacing[1] }}>
        <SkeletonShimmer height={26} width="64%" />
        <SkeletonShimmer height={16} width="48%" />
      </View>

      <View style={[styles.kpiRow, { gap: spacing[2] }]}>
        <SkeletonShimmer height={98} style={styles.flexOne} />
        <SkeletonShimmer height={98} style={styles.flexOne} />
      </View>
      <View style={[styles.kpiRow, { gap: spacing[2] }]}>
        <SkeletonShimmer height={98} style={styles.flexOne} />
        <SkeletonShimmer height={98} style={styles.flexOne} />
      </View>

      <SkeletonShimmer height={260} />
      <SkeletonShimmer height={112} />
      <SkeletonShimmer height={112} />
    </View>
  );
}

interface MarketChangeCardProps {
  readonly item: MarketChangeItem;
  readonly onPress: (ticker: string) => void;
}

function MarketChangeCard({ item, onPress }: MarketChangeCardProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const maxCellScale = typography.numericRules.dynamicType.tableCellMaxScale;

  const cleanName = sanitizeTextVi(item.company_name_vn, "");
  const cleanSector = sanitizeTextVi(item.icb_name_level2, "");
  const pdDisplay = formatPercentVi(item.distress_prob_curr, { decimals: 1 });
  const deltaValue = item.distress_prob_delta;
  const deltaDisplay =
    deltaValue !== null && deltaValue !== undefined && Number.isFinite(deltaValue)
      ? formatPercentPointsVi(deltaValue, 1)
      : null;

  const deltaColor =
    deltaValue === null || deltaValue === undefined || !Number.isFinite(deltaValue) || deltaValue === 0
      ? colors.ink.muted
      : deltaValue > 0
        ? colors.risk.high
        : colors.risk.low;

  const tierChanged =
    Boolean(item.risk_tier_prev) &&
    Boolean(item.risk_tier_curr) &&
    item.risk_tier_prev !== item.risk_tier_curr;

  const newFlagsCount = item.new_red_flag_codes.length;

  return (
    <Pressable
      testID={`s05-market-change-${item.ticker.toUpperCase()}`}
      onPress={() => onPress(item.ticker)}
      accessibilityRole="button"
      accessibilityLabel={`Doanh nghiệp ${item.ticker.toUpperCase()}${cleanName ? ` ${cleanName}` : ""}, xác suất kiệt quệ ${pdDisplay}${deltaDisplay ? `, biến động ${deltaDisplay}` : ""}`}
      style={({ pressed }) => [
        styles.changeCard,
        {
          backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing.semantic.cardPadding,
          gap: spacing[2],
        },
      ]}
    >
      <View style={[styles.changeTopRow, { gap: spacing[2] }]}>
        <View style={styles.changeIdentity}>
          <View style={[styles.tickerLine, { gap: spacing["1_5"] }]}>
            <Text
              numberOfLines={1}
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.sectionTitle.fontSize,
                  lineHeight: typography.scale.sectionTitle.lineHeight,
                  fontWeight: "700",
                },
              ]}
            >
              {item.ticker.toUpperCase()}
            </Text>
            {cleanSector ? (
              <Text
                numberOfLines={1}
                style={{
                  color: colors.ink.subtle,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  lineHeight: typography.scale.caption.lineHeight,
                  flexShrink: 1,
                }}
              >
                {cleanSector}
              </Text>
            ) : null}
          </View>
          {cleanName ? (
            <Text
              numberOfLines={1}
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                lineHeight: typography.scale.bodyCompact.lineHeight,
                fontWeight: "500",
                marginTop: 2,
              }}
            >
              {cleanName}
            </Text>
          ) : null}
        </View>

        <View style={[styles.changeTierWrap, { gap: spacing[1] }]}>
          {tierChanged && item.risk_tier_prev ? (
            <Text
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.subtle,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                },
              ]}
            >
              {`${item.risk_tier_prev} →`}
            </Text>
          ) : null}
          <RiskTierBadge tier={item.risk_tier_curr} compact />
        </View>
      </View>

      <View
        style={[
          styles.changeMetricsRow,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderRadius: radius.md,
            paddingHorizontal: spacing["2_5"],
            paddingVertical: spacing["1_5"],
            gap: spacing[2],
          },
        ]}
      >
        <View style={styles.changeMetricPair}>
          <Text
            style={{
              color: colors.ink.subtle,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            XS kiệt quệ 1Y
          </Text>
          <View style={[styles.pdValueRow, { gap: spacing["1_5"] }]}>
            <Text
              maxFontSizeMultiplier={maxCellScale}
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.monoCell.fontSize,
                  lineHeight: typography.scale.monoCell.lineHeight,
                  fontWeight: "700",
                },
              ]}
            >
              {pdDisplay}
            </Text>
            {deltaDisplay ? (
              <Text
                maxFontSizeMultiplier={maxCellScale}
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: deltaColor,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    lineHeight: typography.scale.caption.lineHeight,
                    fontWeight: "600",
                  },
                ]}
              >
                {deltaDisplay}
              </Text>
            ) : null}
          </View>
        </View>

        <View style={[styles.changeRightMeta, { gap: spacing[1] }]}>
          {newFlagsCount > 0 ? (
            <View
              style={[
                styles.newFlagBadge,
                {
                  backgroundColor: colors.risk.highSoft,
                  borderRadius: radius.sm,
                  paddingHorizontal: spacing["1_5"],
                  paddingVertical: 2,
                  gap: 3,
                },
              ]}
            >
              <AlertTriangleIcon size={12} color={colors.risk.high} />
              <Text
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.risk.high,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "600",
                  },
                ]}
              >
                {`+${formatIntegerVi(newFlagsCount)} cờ đỏ`}
              </Text>
            </View>
          ) : (
            <Text
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.caption.fontSize,
                },
              ]}
            >
              {`${formatIntegerVi(item.red_flag_count_curr)} cờ đỏ`}
            </Text>
          )}
          <ChevronRightIcon size={15} color={colors.ink.subtle} />
        </View>
      </View>
    </Pressable>
  );
}

export function OverviewScreen(): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const { colors, platform, radius, spacing, typography } = useTheme();
  const { scope, periodType, periodEndDate, setScope, setLastTicker } = useGlobalContext();
  const overlays = useOptionalOverlays();

  const [changesFilter, setChangesFilter] = useState<ChangesFilter>("all");
  const [handoffDismissedLocally, setHandoffDismissedLocally] = useState(false);
  const [isManualRefreshing, setIsManualRefreshing] = useState(false);

  const overviewQuery = useMarketOverviewQuery({
    scope,
    periodType,
    periodEndDate,
  });
  const sectorSummaryQuery = useSectorRiskSummaryQuery({
    scope,
    periodType,
    periodEndDate,
  });
  const marketChangesQuery = useMarketChangesQuery({
    scope,
    periodType,
    limit: 10,
  });
  const handoffQuery = useWorkspaceHandoffQuery();
  const dismissHandoff = useDismissHandoff();

  const handoffUpdatedAt = handoffQuery.data?.updated_at ?? null;
  const handoffSourceDevice = handoffQuery.data?.source_device ?? null;
  useEffect(() => {
    if (handoffSourceDevice === "web" && handoffUpdatedAt) {
      setHandoffDismissedLocally(false);
    }
  }, [handoffSourceDevice, handoffUpdatedAt]);

  const activeHandoff = useMemo(() => {
    if (handoffDismissedLocally) return null;
    return isHandoffFreshFromWeb(handoffQuery.data) ? handoffQuery.data : null;
  }, [handoffDismissedLocally, handoffQuery.data]);

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const handleRetryAll = useCallback(() => {
    void overviewQuery.refetch();
    void sectorSummaryQuery.refetch();
    void marketChangesQuery.refetch();
  }, [marketChangesQuery, overviewQuery, sectorSummaryQuery]);

  const handlePullRefresh = useCallback(async () => {
    setIsManualRefreshing(true);
    try {
      await Promise.all([
        overviewQuery.refetch(),
        sectorSummaryQuery.refetch(),
        marketChangesQuery.refetch(),
      ]);
    } finally {
      setIsManualRefreshing(false);
    }
  }, [marketChangesQuery, overviewQuery, sectorSummaryQuery]);

  const handleResumeHandoff = useCallback(() => {
    if (!activeHandoff) return;
    if (activeHandoff.ticker) {
      setLastTicker(activeHandoff.ticker);
    }
    if (activeHandoff.scope === "CONSOLIDATED" || activeHandoff.scope === "SEPARATE") {
      setScope(activeHandoff.scope);
    }
    const targetRoute = resolveHandoffRoute(activeHandoff);
    router.push(targetRoute as Href);
  }, [activeHandoff, router, setLastTicker, setScope]);

  const handleDismissHandoff = useCallback(() => {
    setHandoffDismissedLocally(true);
    dismissHandoff.mutate();
  }, [dismissHandoff]);

  const handleSelectSector = useCallback(
    (icbCodeLevel2: string) => {
      router.push(`/(tabs)/screener?sector=${encodeURIComponent(icbCodeLevel2)}` as Href);
    },
    [router],
  );

  const handleOpenCompany = useCallback(
    (ticker: string) => {
      const cleaned = ticker.trim().toUpperCase();
      if (!cleaned) return;
      setLastTicker(cleaned);
      router.push(`/companies/${encodeURIComponent(cleaned)}` as Href);
    },
    [router, setLastTicker],
  );

  const summary = sectorSummaryQuery.data;
  const snapshotMeta = overviewQuery.data;

  const kpiStats = useMemo(() => {
    if (!summary) return null;
    const total = summary.total_issuers;
    const distressShare = total > 0 ? summary.distress_zone_count / total : 0;
    const beneishShare = total > 0 ? summary.beneish_flagged_count / total : 0;
    const redFlagShare = total > 0 ? summary.high_red_flag_count / total : 0;

    return {
      totalDisplay: formatIntegerVi(total),
      totalSub: `${formatIntegerVi(summary.safe_zone_count)} An toàn · ${formatIntegerVi(summary.grey_zone_count)} Vùng xám`,
      distressDisplay: formatIntegerVi(summary.distress_zone_count),
      distressDelta: `${formatPercentVi(distressShare, { decimals: 1 })} toàn lát cắt`,
      beneishDisplay: formatIntegerVi(summary.beneish_flagged_count),
      beneishDelta: `${formatPercentVi(beneishShare, { decimals: 1 })} M-Score > −1,78`,
      redFlagsDisplay: formatIntegerVi(summary.high_red_flag_count),
      redFlagsDelta: `${formatPercentVi(redFlagShare, { decimals: 1 })} nhiều tín hiệu`,
    };
  }, [summary]);

  const allChanges = useMemo(() => {
    const feedItems = marketChangesQuery.data?.items;
    if (feedItems && feedItems.length > 0) {
      return feedItems;
    }
    return summary?.top_deteriorating ?? [];
  }, [marketChangesQuery.data?.items, summary?.top_deteriorating]);

  const visibleChanges = useMemo(() => {
    const filtered =
      changesFilter === "deteriorated"
        ? allChanges.filter((item) => item.deteriorated)
        : allChanges;
    return filtered.slice(0, 8);
  }, [allChanges, changesFilter]);

  const effectivePeriodDate = summary?.period_end_date ?? periodEndDate;
  const effectivePeriodLabel = formatPeriodLabelVi(effectivePeriodDate, periodType);
  const scopeLabel = STATEMENT_SCOPE_LABELS[scope];
  const periodTypeLabel = periodType === "ANNUAL" ? "Theo Năm" : "Theo Quý";
  const publishedDateLabel = snapshotMeta?.published_at
    ? formatDateVi(snapshotMeta.published_at)
    : null;

  const isPrimaryError = sectorSummaryQuery.isError && !summary;
  const isPrimaryPaused =
    !isPrimaryError && !summary && sectorSummaryQuery.fetchStatus === "paused";
  const isPrimaryLoading =
    !isPrimaryError && !isPrimaryPaused && sectorSummaryQuery.isLoading && !summary;

  const isEmptyResolved =
    Boolean(summary) &&
    !sectorSummaryQuery.isLoading &&
    summary!.sectors.length === 0 &&
    allChanges.length === 0 &&
    summary!.total_issuers === 0;

  return (
    <View testID="s05-overview-screen" style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar variant="root" />

      <ScrollView
        style={styles.flexOne}
        contentInsetAdjustmentBehavior="automatic"
        refreshControl={
          <RefreshControl
            refreshing={isManualRefreshing}
            onRefresh={() => {
              void handlePullRefresh();
            }}
            tintColor={colors.brand.accentInk}
          />
        }
        contentContainerStyle={{
          paddingBottom: spacing[6],
        }}
      >
        {isPrimaryLoading ? (
          <OverviewLoadingSkeleton gutter={gutter} />
        ) : isPrimaryError ? (
          <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[4] }}>
            <ErrorRetry
              testID="s05-error-retry"
              title="Không thể tải tổng quan thị trường"
              message={sectorSummaryQuery.error?.message ?? "Đã xảy ra sự cố kết nối."}
              onRetry={handleRetryAll}
            />
            <LegalFooter />
          </View>
        ) : isPrimaryPaused ? (
          <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[4] }}>
            <ErrorRetry
              testID="s05-offline-retry"
              title="Đang ngoại tuyến · Chưa có dữ liệu lưu sẵn"
              message="Thiết bị đang mất kết nối mạng và chưa có bản lưu tổng quan thị trường cho kỳ đã chọn."
              onRetry={handleRetryAll}
            />
            <LegalFooter />
          </View>
        ) : isEmptyResolved ? (
          <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[4] }}>
            <EmptyState
              testID="s05-empty-state"
              title="Chưa có dữ liệu tổng quan thị trường"
              description="Chưa ghi nhận dữ liệu doanh nghiệp hoặc ngành trong kỳ và phạm vi báo cáo đã chọn."
              actionLabel={overlays ? "Đổi kỳ / phạm vi" : "Tải lại"}
              onAction={overlays ? overlays.openContextSheet : handleRetryAll}
            />
            <LegalFooter />
          </View>
        ) : (
          <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[3] }}>
            {activeHandoff ? (
              <DesktopHandoffBanner
                testID="s05-handoff-banner"
                ticker={activeHandoff.ticker}
                routeLabel={getHandoffRouteLabel(activeHandoff)}
                updatedAtLabel={formatDateVi(activeHandoff.updated_at)}
                onResume={handleResumeHandoff}
                onDismiss={handleDismissHandoff}
              />
            ) : null}

            {sectorSummaryQuery.isError && summary ? (
              <ErrorRetry
                testID="s05-refresh-error"
                title="Không thể làm mới dữ liệu"
                message={sectorSummaryQuery.error?.message ?? "Đang hiển thị bản dữ liệu đã lưu."}
                onRetry={handleRetryAll}
              />
            ) : null}

            <View style={{ gap: spacing[1] }}>
              <Text
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.screenTitle.fontSize,
                  lineHeight: typography.scale.screenTitle.lineHeight,
                  fontWeight: "700",
                }}
              >
                Tổng quan thị trường
              </Text>
              <Text
                selectable
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.bodyCompact.fontSize,
                  lineHeight: typography.scale.bodyCompact.lineHeight,
                }}
              >
                {`${scopeLabel} · ${periodTypeLabel} · ${effectivePeriodLabel}${publishedDateLabel ? ` · Cập nhật ${publishedDateLabel}` : ""}`}
              </Text>
            </View>

            <View style={[styles.actionsRow, { gap: spacing[2] }]}>
              <Button
                testID="s05-goto-screener-btn"
                title="Sàng lọc DN"
                variant="secondary"
                size="sm"
                onPress={() => router.push("/(tabs)/screener" as Href)}
                style={styles.flexOne}
              />
              <Button
                testID="s05-goto-stress-btn"
                title="Stress-Test"
                variant="primary"
                size="sm"
                onPress={() => router.push("/stress-test" as Href)}
                style={styles.flexOne}
              />
            </View>

            {kpiStats ? (
              <View style={{ gap: spacing[2] }}>
                <View style={[styles.kpiRow, { gap: spacing[2] }]}>
                  <KpiMetricTile
                    testID="s05-kpi-total"
                    label="Doanh nghiệp phân tích"
                    value={kpiStats.totalDisplay}
                    subtitle={kpiStats.totalSub}
                    style={styles.flexOne}
                  />
                  <KpiMetricTile
                    testID="s05-kpi-distress"
                    label="Vùng nguy cơ (Z″ < 1,10)"
                    value={kpiStats.distressDisplay}
                    deltaText={kpiStats.distressDelta}
                    deltaTone="high"
                    style={styles.flexOne}
                  />
                </View>

                <View style={[styles.kpiRow, { gap: spacing[2] }]}>
                  <KpiMetricTile
                    testID="s05-kpi-beneish"
                    label="Nghi vấn LN (M-Score)"
                    value={kpiStats.beneishDisplay}
                    deltaText={kpiStats.beneishDelta}
                    deltaTone="mid"
                    style={styles.flexOne}
                  />
                  <KpiMetricTile
                    testID="s05-kpi-redflags"
                    label="Cảnh báo ≥ 2 cờ đỏ"
                    value={kpiStats.redFlagsDisplay}
                    deltaText={kpiStats.redFlagsDelta}
                    deltaTone="high"
                    style={styles.flexOne}
                  />
                </View>
              </View>
            ) : null}

            <View
              style={[
                styles.sectionCard,
                {
                  backgroundColor: colors.surface.surface,
                  borderColor: colors.border.default,
                  borderRadius: radius.lg,
                  padding: spacing.semantic.cardPadding,
                  gap: spacing["2_5"],
                },
              ]}
            >
              <View style={{ gap: 2 }}>
                <Text
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.sectionTitle.fontSize,
                    lineHeight: typography.scale.sectionTitle.lineHeight,
                    fontWeight: "600",
                  }}
                >
                  Bản đồ nhiệt rủi ro ngành (ICB cấp 2)
                </Text>
                <Text
                  style={{
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    lineHeight: typography.scale.caption.lineHeight,
                  }}
                >
                  Chạm vào một ô ngành để lọc danh sách doanh nghiệp theo ngành đó
                </Text>
              </View>

              {summary && summary.sectors.length > 0 ? (
                <SectorHeatmapSvg
                  sectors={summary.sectors}
                  onSelectSector={handleSelectSector}
                />
              ) : (
                <EmptyState
                  title="Chưa có phân bổ ngành"
                  description="Chưa có dữ liệu nhóm ngành ICB cấp 2 trong kỳ này."
                />
              )}
            </View>

            <View style={{ gap: spacing[2] }}>
              <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
                <View style={styles.flexOne}>
                  <Text
                    style={{
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.sectionTitle.fontSize,
                      lineHeight: typography.scale.sectionTitle.lineHeight,
                      fontWeight: "600",
                    }}
                  >
                    Biến động rủi ro kỳ mới
                  </Text>
                  <Text
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      lineHeight: typography.scale.caption.lineHeight,
                    }}
                  >
                    Doanh nghiệp có thay đổi xác suất kiệt quệ, bậc cảnh báo hoặc cờ đỏ
                  </Text>
                </View>

                <Button
                  testID="s05-changes-see-all"
                  title="Xem tất cả"
                  variant="ghost"
                  size="sm"
                  onPress={() => router.push("/(tabs)/screener" as Href)}
                />
              </View>

              <SegmentedTabs
                testID="s05-changes-filter-tabs"
                options={CHANGES_FILTER_OPTIONS}
                value={changesFilter}
                onChange={setChangesFilter}
              />

              {marketChangesQuery.isLoading && !marketChangesQuery.data && allChanges.length === 0 ? (
                <View style={{ gap: spacing[2] }}>
                  <SkeletonShimmer height={96} />
                  <SkeletonShimmer height={96} />
                </View>
              ) : marketChangesQuery.isError && allChanges.length === 0 ? (
                <ErrorRetry
                  testID="s05-changes-error"
                  title="Không thể tải biến động thị trường"
                  message={marketChangesQuery.error?.message ?? "Vui lòng thử lại."}
                  onRetry={() => {
                    void marketChangesQuery.refetch();
                  }}
                />
              ) : !marketChangesQuery.data &&
                allChanges.length === 0 &&
                marketChangesQuery.fetchStatus === "paused" ? (
                <ErrorRetry
                  testID="s05-changes-offline"
                  title="Đang ngoại tuyến"
                  message="Chưa thể tải biến động thị trường mới khi thiết bị mất kết nối."
                  onRetry={() => {
                    void marketChangesQuery.refetch();
                  }}
                />
              ) : visibleChanges.length === 0 ? (
                <EmptyState
                  testID="s05-changes-empty"
                  title="Chưa ghi nhận biến động nổi bật"
                  description="Không có doanh nghiệp nào khớp bộ lọc biến động giữa hai kỳ liền kề."
                />
              ) : (
                <View style={{ gap: spacing[2] }}>
                  {visibleChanges.map((item) => (
                    <MarketChangeCard
                      key={item.issuer_id}
                      item={item}
                      onPress={handleOpenCompany}
                    />
                  ))}
                </View>
              )}
            </View>

            <LegalFooter />
          </View>
        )}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
    minWidth: 0,
  },
  actionsRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  kpiRow: {
    flexDirection: "row",
    alignItems: "stretch",
  },
  sectionCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  sectionHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  changeCard: {
    borderWidth: 1,
    borderCurve: "continuous",
    minHeight: 44,
  },
  changeTopRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
  },
  changeIdentity: {
    flex: 1,
    flexShrink: 1,
    minWidth: 0,
  },
  tickerLine: {
    flexDirection: "row",
    alignItems: "baseline",
  },
  changeTierWrap: {
    flexDirection: "row",
    alignItems: "center",
    flexShrink: 0,
  },
  changeMetricsRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderCurve: "continuous",
  },
  changeMetricPair: {
    flexShrink: 1,
    minWidth: 0,
  },
  pdValueRow: {
    flexDirection: "row",
    alignItems: "baseline",
    marginTop: 2,
  },
  changeRightMeta: {
    flexDirection: "row",
    alignItems: "center",
    flexShrink: 0,
  },
  newFlagBadge: {
    flexDirection: "row",
    alignItems: "center",
    borderCurve: "continuous",
  },
});
