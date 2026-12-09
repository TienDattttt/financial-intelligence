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

import { useMetaPeriodsQuery } from "@/api/queries/meta-and-issuers";
import {
  applyWorkspaceHandoffContext,
  isHandoffFreshFromWeb,
  useDismissHandoff,
  useMarketChangesQuery,
  useMarketOverviewQuery,
  useSectorRiskSummaryQuery,
  useWorkspaceHandoffQuery,
  type MarketChangeItem,
  type WorkspaceHandoffResponse,
} from "@/api/queries/overview";
import { useWatchlistsQuery } from "@/api/queries/workspace";
import { useSession } from "@/auth/session-provider";
import { getGuestWatchlistTickers } from "@/cache/guest-watchlist-store";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  AlertTriangleIcon,
  Button,
  ChevronRightIcon,
  ContinuityTopBar,
  DesktopHandoffBanner,
  EmptyState,
  ErrorRetry,
  LegalFooter,
  RiskTierBadge,
  SegmentedTabs,
  SkeletonShimmer,
  type TabOption,
} from "@/components";
import { SectorHeatmapSvg } from "@/components/charts/sector-heatmap-svg";
import {
  RiskDistributionBar,
  type RiskDistributionSegment,
} from "@/components/finance-visuals";
import { STATEMENT_SCOPE_LABELS, useGlobalContext } from "@/context/global-context";
import { useOptionalOverlays } from "@/screens/overlays/overlay-provider";
import { useTheme } from "@/theme/theme-context";
import {
  MINUS_SIGN,
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatIntegerVi,
  formatNumberVi,
  formatPercentPointsVi,
  formatPercentVi,
  formatPeriodLabelVi,
} from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";

type ChangesFilter = "all" | "deteriorated";
type OverviewFeedTab = "market" | "watchlist";

const QUICK_OPEN_TICKERS: readonly string[] = ["HPG", "DGC", "FPT", "VNM", "MWG"];
const MAX_FEED_ITEMS = 12;

const CHANGES_FILTER_OPTIONS: readonly TabOption<ChangesFilter>[] = [
  { key: "all", label: "Tất cả", testID: "s05-changes-filter-all" },
  { key: "deteriorated", label: "Suy giảm", testID: "s05-changes-filter-deteriorated" },
];

const ALTMAN_SHORT_LABELS_VI: Readonly<Record<string, string>> = {
  SAFE_ZONE: "An toàn",
  GREY_ZONE: "Vùng xám",
  DISTRESS_ZONE: "Nguy cơ",
};

function resolveHandoffRoute(handoff: WorkspaceHandoffResponse): string {
  const ticker = handoff.ticker?.trim().toUpperCase() ?? "";
  const rawTab = handoff.tab?.trim() ?? "";
  const lowerTab = rawTab.toLowerCase();
  const normalizedTab =
    lowerTab === "lineage" ? "filings" : lowerTab === "risk" ? "model" : rawTab;
  if (ticker) {
    const base = `/companies/${encodeURIComponent(ticker)}`;
    return normalizedTab ? `${base}?tab=${encodeURIComponent(normalizedTab)}` : base;
  }
  const rawRoute = handoff.route.trim();
  if (!rawRoute.startsWith("/") || rawRoute.startsWith("//") || rawRoute.includes("://")) return "/";
  if (rawRoute === "/screener" || rawRoute.startsWith("/screener?")) {
    return rawRoute.replace("/screener", "/(tabs)/screener");
  }
  if (rawRoute === "/watchlist" || rawRoute.startsWith("/watchlist?")) {
    return rawRoute.replace("/watchlist", "/(tabs)/watchlist");
  }
  return rawRoute;
}

function getHandoffRouteLabel(
  handoff: WorkspaceHandoffResponse,
  fallbackPeriodType: string = "QUARTER",
): string {
  let baseLabel = "Phiên làm việc gần nhất";
  if (handoff.ticker) baseLabel = "Hồ sơ doanh nghiệp";
  else if (handoff.route.startsWith("/screener")) baseLabel = "Sàng lọc doanh nghiệp";
  else if (handoff.route.startsWith("/watchlist")) baseLabel = "Danh sách theo dõi";
  else if (handoff.route.startsWith("/stress-test")) baseLabel = "Mô phỏng kịch bản sốc";
  else if (handoff.route.startsWith("/compare")) baseLabel = "So sánh doanh nghiệp";
  else if (handoff.route.startsWith("/alerts")) baseLabel = "Hộp thư cảnh báo";

  const rawPeriod = handoff.period?.trim() ?? "";
  if (/^\d{4}-\d{2}-\d{2}$/.test(rawPeriod)) {
    return `${baseLabel} · ${formatPeriodLabelVi(rawPeriod, fallbackPeriodType)}`;
  }
  const prefixed = rawPeriod.match(/^(ANNUAL|QUARTER):(\d{4}-\d{2}-\d{2})$/i);
  if (prefixed) {
    return `${baseLabel} · ${formatPeriodLabelVi(prefixed[2], prefixed[1].toUpperCase())}`;
  }
  return baseLabel;
}

function formatTopRiskLabel(percentile: number | null | undefined): string | null {
  if (typeof percentile !== "number" || !Number.isFinite(percentile)) return null;
  const topPct = Math.max(0.1, 100 - Math.max(0, Math.min(100, percentile)));
  return topPct > 50
    ? `An toàn ${formatNumberVi(Math.min(99.9, topPct), 0)}%`
    : `Top ${formatNumberVi(topPct, topPct < 10 ? 1 : 0)}%`;
}

function formatQoqDelta(
  curr: number,
  prev: number | null | undefined,
): { readonly label: string; readonly diff: number } | null {
  if (typeof prev !== "number" || !Number.isFinite(prev)) return null;
  const diff = curr - prev;
  if (diff === 0) return { label: "0 kỳ trước", diff: 0 };
  const sign = diff > 0 ? "+" : MINUS_SIGN;
  return { label: `${sign}${formatIntegerVi(Math.abs(diff))} kỳ trước`, diff };
}

function OverviewLoadingSkeleton({ gutter }: { readonly gutter: number }): React.ReactElement {
  const { spacing } = useTheme();
  return (
    <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[3] }}>
      <View style={{ gap: spacing[1] }}>
        <SkeletonShimmer height={26} width="64%" />
        <SkeletonShimmer height={16} width="48%" />
      </View>
      <SkeletonShimmer height={36} />
      <SkeletonShimmer height={184} />
      <SkeletonShimmer height={72} />
      <SkeletonShimmer height={260} />
      <SkeletonShimmer height={112} />
    </View>
  );
}

interface KpiMatrixCellProps {
  readonly testID: string;
  readonly label: string;
  readonly value: string;
  readonly shareText: string;
  readonly shareRatio: number;
  readonly barTone: "low" | "mid" | "high" | "accent";
  readonly qoqDelta?: { readonly label: string; readonly diff: number } | null;
  readonly higherIsBad?: boolean;
  readonly onPress: () => void;
}

function KpiMatrixCell({
  testID,
  label,
  value,
  shareText,
  shareRatio,
  barTone,
  qoqDelta,
  higherIsBad = true,
  onPress,
}: KpiMatrixCellProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const maxScale = typography.numericRules.dynamicType.tableCellMaxScale;
  const barColor =
    barTone === "high"
      ? colors.risk.high
      : barTone === "mid"
        ? colors.risk.mid
        : barTone === "low"
          ? colors.risk.low
          : colors.brand.accentInk;
  const qoqColor =
    !qoqDelta || qoqDelta.diff === 0
      ? colors.ink.subtle
      : higherIsBad
        ? qoqDelta.diff > 0
          ? colors.risk.high
          : colors.risk.low
        : colors.ink.muted;
  const clampedShare = Math.max(0, Math.min(100, shareRatio * 100));

  return (
    <Pressable
      testID={testID}
      onPress={() => {
        void triggerFilterToggleHaptic();
        onPress();
      }}
      accessibilityRole="button"
      accessibilityLabel={`${label}: ${value}, ${shareText}. Chạm để sàng lọc danh sách tương ứng.`}
      style={({ pressed }) => [
        styles.kpiCell,
        { padding: spacing[3], backgroundColor: pressed ? colors.surface.surfaceHover : "transparent" },
      ]}
    >
      <View style={styles.kpiCellTopRow}>
        <Text numberOfLines={1} style={[typography.scale.caption, { color: colors.ink.muted, fontWeight: "600", flex: 1 }]}>
          {label}
        </Text>
        <ChevronRightIcon size={13} color={colors.ink.subtle} />
      </View>

      <View style={[styles.kpiValueLine, { marginTop: spacing[1] }]}>
        <Text
          testID={`${testID}-value`}
          numberOfLines={1}
          maxFontSizeMultiplier={maxScale}
          style={[TABULAR_NUMS_STYLE, typography.scale.monoKpi, { color: colors.ink.primary }]}
        >
          {value}
        </Text>
        {qoqDelta ? (
          <Text
            testID={`${testID}-qoq`}
            numberOfLines={1}
            maxFontSizeMultiplier={maxScale}
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: qoqColor,
                fontFamily: typography.fontFamily.monoPrimary,
                // optical: 10px compact QoQ delta badge beside KPI figure
                fontSize: 10,
                fontWeight: "600",
              },
            ]}
          >
            {qoqDelta.label}
          </Text>
        ) : null}
      </View>

      <Text numberOfLines={1} style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.subtle, marginTop: 2 }]}>
        {shareText}
      </Text>

      <View style={[styles.kpiShareTrack, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.pill, marginTop: spacing["1_5"] }]}>
        {clampedShare > 0 ? (
          <View style={[styles.kpiShareFill, { width: `${Math.max(4, clampedShare)}%`, backgroundColor: barColor, borderRadius: radius.pill }]} />
        ) : null}
      </View>
    </Pressable>
  );
}

interface MarketChangeRowProps {
  readonly item: MarketChangeItem;
  readonly showTopDivider: boolean;
  readonly onPress: (ticker: string) => void;
}

function MarketChangeRow({ item, showTopDivider, onPress }: MarketChangeRowProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const maxCellScale = typography.numericRules.dynamicType.tableCellMaxScale;
  const cleanName = sanitizeTextVi(item.company_name_vn, "");
  const cleanSector = sanitizeTextVi(item.icb_name_level2, "");
  const pdDisplay = formatPercentVi(item.distress_prob_curr, { decimals: 1 });
  const deltaValue = item.distress_prob_delta;
  const deltaDisplay =
    typeof deltaValue === "number" && Number.isFinite(deltaValue)
      ? formatPercentPointsVi(deltaValue, 1)
      : null;
  const deltaColor =
    typeof deltaValue !== "number" || !Number.isFinite(deltaValue) || deltaValue === 0
      ? colors.ink.muted
      : deltaValue > 0
        ? colors.risk.high
        : colors.risk.low;
  const tierChanged =
    Boolean(item.risk_tier_prev) &&
    Boolean(item.risk_tier_curr) &&
    item.risk_tier_prev !== item.risk_tier_curr;
  const altmanChanged =
    Boolean(item.altman_zone_prev) &&
    Boolean(item.altman_zone_curr) &&
    item.altman_zone_prev !== item.altman_zone_curr;
  const altmanTransitionLabel = altmanChanged
    ? `${ALTMAN_SHORT_LABELS_VI[item.altman_zone_prev ?? ""] ?? item.altman_zone_prev} → ${ALTMAN_SHORT_LABELS_VI[item.altman_zone_curr ?? ""] ?? item.altman_zone_curr}`
    : null;
  const topRiskLabel = formatTopRiskLabel(item.risk_market_percentile_curr);
  const liftLabel =
    typeof item.relative_risk_lift_curr === "number" && Number.isFinite(item.relative_risk_lift_curr)
      ? `${formatNumberVi(item.relative_risk_lift_curr, 1)}× nền`
      : null;
  const newFlagsCount = item.new_red_flag_codes.length;
  const resolvedFlagsCount = item.resolved_red_flag_codes.length;

  const altmanTone =
    item.altman_zone_curr === "DISTRESS_ZONE"
      ? { bg: colors.risk.highSoft, fg: colors.risk.high }
      : item.altman_zone_curr === "SAFE_ZONE"
        ? { bg: colors.risk.lowSoft, fg: colors.risk.low }
        : { bg: colors.risk.midSoft, fg: colors.risk.mid };

  return (
    <Pressable
      testID={`s05-market-change-${item.ticker.toUpperCase()}`}
      onPress={() => onPress(item.ticker)}
      accessibilityRole="button"
      accessibilityLabel={`Doanh nghiệp ${item.ticker.toUpperCase()}${cleanName ? ` ${cleanName}` : ""}, xác suất kiệt quệ ${pdDisplay}${deltaDisplay ? `, biến động ${deltaDisplay}` : ""}`}
      style={({ pressed }) => [
        styles.changeRow,
        {
          borderTopWidth: showTopDivider ? StyleSheet.hairlineWidth : 0,
          borderTopColor: colors.border.default,
          backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
          paddingHorizontal: spacing[3],
          paddingVertical: spacing["2_5"],
          gap: spacing["1_5"],
        },
      ]}
    >
      <View style={[styles.changeTopRow, { gap: spacing[2] }]}>
        <View style={styles.changeIdentity}>
          <View style={[styles.tickerLine, { gap: spacing["1_5"] }]}>
            <Text numberOfLines={1} style={[TABULAR_NUMS_STYLE, typography.scale.sectionTitle, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontWeight: "700" }]}>
              {item.ticker.toUpperCase()}
            </Text>
            {cleanSector ? <Text numberOfLines={1} style={[typography.scale.caption, { color: colors.ink.subtle, flexShrink: 1 }]}>{cleanSector}</Text> : null}
          </View>
          {cleanName ? <Text numberOfLines={1} style={[typography.scale.bodyCompact, { color: colors.ink.muted, fontWeight: "500" }]}>{cleanName}</Text> : null}
        </View>

        <View style={[styles.changeTierWrap, { gap: spacing[1] }]}>
          {tierChanged && item.risk_tier_prev ? (
            <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary, fontWeight: "600" }]}>
              {`${item.risk_tier_prev} →`}
            </Text>
          ) : null}
          <RiskTierBadge tier={item.risk_tier_curr} compact />
          <ChevronRightIcon size={14} color={colors.ink.subtle} />
        </View>
      </View>

      <View style={[styles.pdValueRow, { gap: spacing["1_5"] }]}>
        <Text maxFontSizeMultiplier={maxCellScale} style={[TABULAR_NUMS_STYLE, typography.scale.monoCell, { color: colors.ink.primary, fontWeight: "700" }]}>{pdDisplay}</Text>
        {deltaDisplay ? <Text maxFontSizeMultiplier={maxCellScale} style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: deltaColor, fontFamily: typography.fontFamily.monoPrimary, fontWeight: "600" }]}>{deltaDisplay}</Text> : null}
        {topRiskLabel ? <Text maxFontSizeMultiplier={maxCellScale} style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary }]}>{`· ${topRiskLabel}`}</Text> : null}
        {liftLabel ? <Text maxFontSizeMultiplier={maxCellScale} style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary }]}>{`· ${liftLabel}`}</Text> : null}
      </View>

      {altmanTransitionLabel || newFlagsCount > 0 || resolvedFlagsCount > 0 || item.red_flag_count_curr > 0 ? (
        <View style={[styles.pillsWrap, { gap: spacing["1_5"] }]}>
          {altmanTransitionLabel ? (
            <View style={[styles.miniBadge, { backgroundColor: altmanTone.bg, borderRadius: radius.sm, paddingHorizontal: spacing["1_5"] }]}>
              <Text style={[typography.scale.caption, { color: altmanTone.fg, fontWeight: "600" }]}>{`Z″: ${altmanTransitionLabel}`}</Text>
            </View>
          ) : null}
          {newFlagsCount > 0 ? (
            <View style={[styles.miniBadge, { backgroundColor: colors.risk.highSoft, borderRadius: radius.sm, paddingHorizontal: spacing["1_5"], gap: 3 }]}>
              <AlertTriangleIcon size={11} color={colors.risk.high} />
              <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.risk.high, fontFamily: typography.fontFamily.monoPrimary, fontWeight: "600" }]}>{`+${formatIntegerVi(newFlagsCount)} cờ đỏ`}</Text>
            </View>
          ) : null}
          {resolvedFlagsCount > 0 ? (
            <View style={[styles.miniBadge, { backgroundColor: colors.risk.lowSoft, borderRadius: radius.sm, paddingHorizontal: spacing["1_5"] }]}>
              <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.risk.low, fontFamily: typography.fontFamily.monoPrimary, fontWeight: "600" }]}>{`${MINUS_SIGN}${formatIntegerVi(resolvedFlagsCount)} cờ đỏ`}</Text>
            </View>
          ) : null}
          {newFlagsCount === 0 && resolvedFlagsCount === 0 && item.red_flag_count_curr > 0 ? (
            <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary }]}>{`${formatIntegerVi(item.red_flag_count_curr)} cờ đỏ`}</Text>
          ) : null}
        </View>
      ) : null}
    </Pressable>
  );
}

export function OverviewScreen(): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const { colors, platform, radius, spacing, typography } = useTheme();
  const {
    scope,
    periodType,
    periodEndDate,
    setScope,
    setPeriod,
    setPeriodType,
    setLastTicker,
  } = useGlobalContext();
  const overlays = useOptionalOverlays();
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";

  const [feedTab, setFeedTab] = useState<OverviewFeedTab>("market");
  const [changesFilter, setChangesFilter] = useState<ChangesFilter>("all");
  const [handoffDismissedLocally, setHandoffDismissedLocally] = useState(false);
  const [isManualRefreshing, setIsManualRefreshing] = useState(false);
  const [guestWatchlistTickers, setGuestWatchlistTickers] = useState<string[]>([]);

  useEffect(() => {
    if (isAuthenticated) return;
    let active = true;
    void getGuestWatchlistTickers()
      .then((tickers) => {
        if (active) setGuestWatchlistTickers(tickers);
      })
      .catch(() => {
        if (active) setGuestWatchlistTickers([]);
      });
    return () => {
      active = false;
    };
  }, [isAuthenticated]);

  const metaPeriodsQuery = useMetaPeriodsQuery();
  const overviewQuery = useMarketOverviewQuery({ scope, periodType, periodEndDate });
  const sectorSummaryQuery = useSectorRiskSummaryQuery({ scope, periodType, periodEndDate });

  const summary = sectorSummaryQuery.data;
  const effectivePeriodDate = summary?.period_end_date ?? periodEndDate;

  const prevPeriodDate = useMemo<string | null>(() => {
    const periodsList = metaPeriodsQuery.data?.available_periods?.[scope]?.[periodType];
    if (!Array.isArray(periodsList) || periodsList.length < 2) return null;
    const sortedDesc = [...periodsList].sort((a, b) => b.localeCompare(a));
    if (!effectivePeriodDate) return sortedDesc[1] ?? null;
    const currIdx = sortedDesc.indexOf(effectivePeriodDate);
    if (currIdx >= 0 && currIdx + 1 < sortedDesc.length) return sortedDesc[currIdx + 1];
    return sortedDesc.find((d) => d < effectivePeriodDate) ?? null;
  }, [effectivePeriodDate, metaPeriodsQuery.data?.available_periods, periodType, scope]);

  const prevSectorSummaryQuery = useSectorRiskSummaryQuery({
    scope,
    periodType,
    periodEndDate: prevPeriodDate,
    enabled: Boolean(prevPeriodDate && summary),
  });

  const marketChangesQuery = useMarketChangesQuery({ scope, periodType, limit: MAX_FEED_ITEMS });
  const watchlistsQuery = useWatchlistsQuery({ enabled: isAuthenticated });

  const watchlistTickers = useMemo<readonly string[]>(() => {
    if (!isAuthenticated) return guestWatchlistTickers;
    const lists = watchlistsQuery.data?.watchlists ?? [];
    const defaultList = lists.find((w) => w.is_default) ?? lists[0];
    return defaultList ? defaultList.items : [];
  }, [guestWatchlistTickers, isAuthenticated, watchlistsQuery.data?.watchlists]);

  const watchlistChangesQuery = useMarketChangesQuery({
    scope,
    periodType,
    limit: MAX_FEED_ITEMS,
    tickers: watchlistTickers.length > 0 ? watchlistTickers : null,
    enabled: feedTab === "watchlist" && watchlistTickers.length > 0,
  });

  const handoffQuery = useWorkspaceHandoffQuery();
  const dismissHandoff = useDismissHandoff();

  const handoffUpdatedAt = handoffQuery.data?.updated_at ?? null;
  const handoffSourceDevice = handoffQuery.data?.source_device ?? null;
  const handoffSig =
    handoffSourceDevice === "web" && handoffUpdatedAt
      ? `${handoffSourceDevice}|${handoffUpdatedAt}`
      : null;
  const [prevHandoffSig, setPrevHandoffSig] = useState<string | null>(handoffSig);
  if (prevHandoffSig !== handoffSig) {
    setPrevHandoffSig(handoffSig);
    if (handoffSig) {
      setHandoffDismissedLocally(false);
    }
  }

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
        ...(feedTab === "watchlist" && watchlistTickers.length > 0
          ? [watchlistChangesQuery.refetch()]
          : []),
      ]);
    } finally {
      setIsManualRefreshing(false);
    }
  }, [feedTab, marketChangesQuery, overviewQuery, sectorSummaryQuery, watchlistChangesQuery, watchlistTickers.length]);

  const handleResumeHandoff = useCallback(() => {
    if (!activeHandoff) return;
    applyWorkspaceHandoffContext(
      activeHandoff,
      { setLastTicker, setScope, setPeriod, setPeriodType },
      periodType,
    );
    router.push(resolveHandoffRoute(activeHandoff) as Href);
  }, [activeHandoff, periodType, router, setLastTicker, setPeriod, setPeriodType, setScope]);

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

  const snapshotMeta = overviewQuery.data;
  const prevSummary = prevSectorSummaryQuery.data;

  const kpiStats = useMemo(() => {
    if (!summary) return null;
    const total = summary.total_issuers;
    const safeShare = total > 0 ? summary.safe_zone_count / total : 0;
    const distressShare = total > 0 ? summary.distress_zone_count / total : 0;
    const beneishShare = total > 0 ? summary.beneish_flagged_count / total : 0;
    const redFlagShare = total > 0 ? summary.high_red_flag_count / total : 0;
    return {
      totalDisplay: formatIntegerVi(total),
      totalShare: safeShare,
      totalSub: `${formatIntegerVi(summary.safe_zone_count)} An toàn · ${formatIntegerVi(summary.grey_zone_count)} Xám`,
      totalQoq: formatQoqDelta(total, prevSummary?.total_issuers),
      distressDisplay: formatIntegerVi(summary.distress_zone_count),
      distressShare,
      distressSub: `${formatPercentVi(distressShare, { decimals: 1 })} toàn lát cắt`,
      distressQoq: formatQoqDelta(summary.distress_zone_count, prevSummary?.distress_zone_count),
      beneishDisplay: formatIntegerVi(summary.beneish_flagged_count),
      beneishShare,
      beneishSub: `${formatPercentVi(beneishShare, { decimals: 1 })} M > −1,78`,
      beneishQoq: formatQoqDelta(summary.beneish_flagged_count, prevSummary?.beneish_flagged_count),
      redFlagsDisplay: formatIntegerVi(summary.high_red_flag_count),
      redFlagShare,
      redFlagsSub: `${formatPercentVi(redFlagShare, { decimals: 1 })} nhiều tín hiệu`,
      redFlagsQoq: formatQoqDelta(summary.high_red_flag_count, prevSummary?.high_red_flag_count),
    };
  }, [prevSummary, summary]);

  const healthSegments = useMemo<readonly RiskDistributionSegment[]>(() => {
    if (!summary) return [];
    const unclassified = Math.max(
      0,
      summary.total_issuers - summary.safe_zone_count - summary.grey_zone_count - summary.distress_zone_count,
    );
    return [
      { key: "safe", label: "An toàn", count: summary.safe_zone_count, tone: "low", testID: "s05-health-seg-safe", onPress: () => router.push("/(tabs)/screener?altman_zone=SAFE_ZONE" as Href) },
      { key: "grey", label: "Vùng xám", count: summary.grey_zone_count, tone: "mid", testID: "s05-health-seg-grey", onPress: () => router.push("/(tabs)/screener?altman_zone=GREY_ZONE" as Href) },
      { key: "distress", label: "Nguy cơ", count: summary.distress_zone_count, tone: "high", testID: "s05-health-seg-distress", onPress: () => router.push("/(tabs)/screener?altman_zone=DISTRESS_ZONE" as Href) },
      { key: "unclassified", label: "Chưa phân loại", count: unclassified, tone: "neutral", testID: "s05-health-seg-unclassified", onPress: () => router.push("/(tabs)/screener" as Href) },
    ];
  }, [router, summary]);

  const allChanges = useMemo(() => {
    const feedItems = marketChangesQuery.data?.items;
    return feedItems && feedItems.length > 0 ? feedItems : (summary?.top_deteriorating ?? []);
  }, [marketChangesQuery.data?.items, summary?.top_deteriorating]);

  const visibleChanges = useMemo(
    () => (changesFilter === "deteriorated" ? allChanges.filter((item) => item.deteriorated) : allChanges).slice(0, MAX_FEED_ITEMS),
    [allChanges, changesFilter],
  );

  const feedTabOptions = useMemo<readonly TabOption<OverviewFeedTab>[]>(
    () => [
      { key: "market", label: "Biến động kỳ mới", testID: "s05-feed-tab-market" },
      { key: "watchlist", label: `Theo dõi (${formatIntegerVi(watchlistTickers.length)})`, testID: "s05-feed-tab-watchlist" },
    ],
    [watchlistTickers.length],
  );

  const effectivePeriodLabel = formatPeriodLabelVi(effectivePeriodDate, periodType);
  const scopeLabel = STATEMENT_SCOPE_LABELS[scope];
  const periodTypeLabel = periodType === "ANNUAL" ? "Theo Năm" : "Theo Quý";
  const publishedDateLabel = snapshotMeta?.published_at ? formatDateVi(snapshotMeta.published_at) : null;

  const isPrimaryError = sectorSummaryQuery.isError && !summary;
  const isPrimaryPaused = !isPrimaryError && !summary && sectorSummaryQuery.fetchStatus === "paused";
  const isPrimaryLoading = !isPrimaryError && !isPrimaryPaused && sectorSummaryQuery.isLoading && !summary;
  const isEmptyResolved =
    Boolean(summary) &&
    !sectorSummaryQuery.isLoading &&
    summary!.sectors.length === 0 &&
    allChanges.length === 0 &&
    summary!.total_issuers === 0;
  const watchlistItems = watchlistChangesQuery.data?.items ?? [];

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
        contentContainerStyle={{ paddingBottom: spacing[6] }}
      >
        {isPrimaryLoading ? (
          <OverviewLoadingSkeleton gutter={gutter} />
        ) : isPrimaryError ? (
          <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[4] }}>
            <ErrorRetry testID="s05-error-retry" title="Không thể tải tổng quan thị trường" message={sectorSummaryQuery.error?.message ?? "Đã xảy ra sự cố kết nối."} onRetry={handleRetryAll} />
            <LegalFooter />
          </View>
        ) : isPrimaryPaused ? (
          <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[4] }}>
            <ErrorRetry testID="s05-offline-retry" title="Đang ngoại tuyến · Chưa có dữ liệu lưu sẵn" message="Thiết bị đang mất kết nối mạng và chưa có bản lưu tổng quan thị trường cho kỳ đã chọn." onRetry={handleRetryAll} />
            <LegalFooter />
          </View>
        ) : isEmptyResolved ? (
          <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[4] }}>
            <EmptyState testID="s05-empty-state" title="Chưa có dữ liệu tổng quan thị trường" description="Chưa ghi nhận dữ liệu doanh nghiệp hoặc ngành trong kỳ và phạm vi báo cáo đã chọn." actionLabel={overlays ? "Đổi kỳ / phạm vi" : "Tải lại"} onAction={overlays ? overlays.openContextSheet : handleRetryAll} />
            <LegalFooter />
          </View>
        ) : (
          <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[3] }}>
            {activeHandoff ? (
              <DesktopHandoffBanner testID="s05-handoff-banner" ticker={activeHandoff.ticker} routeLabel={getHandoffRouteLabel(activeHandoff, periodType)} updatedAtLabel={formatDateVi(activeHandoff.updated_at)} onResume={handleResumeHandoff} onDismiss={handleDismissHandoff} />
            ) : null}
            {sectorSummaryQuery.isError && summary ? (
              <ErrorRetry testID="s05-refresh-error" title="Không thể làm mới dữ liệu" message={sectorSummaryQuery.error?.message ?? "Đang hiển thị bản dữ liệu đã lưu."} onRetry={handleRetryAll} />
            ) : null}

            <View style={{ gap: spacing[2] }}>
              <View style={[styles.headerTopRow, { gap: spacing[2] }]}>
                <View style={styles.flexOne}>
                  <Text style={[typography.scale.screenTitle, { color: colors.ink.primary }]}>Tổng quan thị trường</Text>
                  <Text selectable numberOfLines={2} style={[typography.scale.caption, { color: colors.ink.muted, marginTop: 2 }]}>
                    {`${scopeLabel} · ${periodTypeLabel} · ${effectivePeriodLabel}${publishedDateLabel ? ` · Cập nhật ${publishedDateLabel}` : ""}`}
                  </Text>
                </View>

                <View style={[styles.compactActions, { gap: spacing["1_5"] }]}>
                  <Pressable
                    testID="s05-goto-screener-btn"
                    onPress={() => router.push("/(tabs)/screener" as Href)}
                    hitSlop={{ top: 5, bottom: 5, left: 2, right: 2 }}
                    accessibilityRole="button"
                    accessibilityLabel="Mở sàng lọc doanh nghiệp"
                    style={({ pressed }) => [styles.compactActionPill, { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface, borderColor: colors.border.strong, borderRadius: radius.pill, paddingHorizontal: spacing["2_5"] }]}
                  >
                    <Text style={[typography.scale.caption, { color: colors.ink.primary, fontWeight: "600" }]}>Sàng lọc</Text>
                  </Pressable>
                  <Pressable
                    testID="s05-goto-stress-btn"
                    onPress={() => router.push("/stress-test" as Href)}
                    hitSlop={{ top: 5, bottom: 5, left: 2, right: 2 }}
                    accessibilityRole="button"
                    accessibilityLabel="Mở mô phỏng kịch bản sốc Stress-Test"
                    style={({ pressed }) => [styles.compactActionPill, { backgroundColor: pressed ? colors.brand.primaryHover : colors.brand.primary, borderColor: colors.brand.primary, borderRadius: radius.pill, paddingHorizontal: spacing["2_5"] }]}
                  >
                    <Text style={[typography.scale.caption, { color: colors.brand.primaryForeground, fontWeight: "700" }]}>Stress-Test</Text>
                  </Pressable>
                </View>
              </View>

              <ScrollView testID="s05-quick-tickers-strip" horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={[styles.quickStripContent, { gap: spacing["1_5"] }]}>
                <Text style={[typography.scale.caption, { color: colors.ink.subtle, fontWeight: "600", marginRight: 2 }]}>Mở nhanh:</Text>
                {QUICK_OPEN_TICKERS.map((ticker) => (
                  <Pressable
                    key={ticker}
                    testID={`s05-quick-ticker-${ticker}`}
                    onPress={() => {
                      void triggerFilterToggleHaptic();
                      handleOpenCompany(ticker);
                    }}
                    hitSlop={{ top: 6, bottom: 6 }}
                    accessibilityRole="button"
                    accessibilityLabel={`Mở nhanh hồ sơ doanh nghiệp ${ticker}`}
                    style={({ pressed }) => [styles.quickTickerPill, { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.pill, paddingHorizontal: spacing["2_5"], gap: 3 }]}
                  >
                    <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontWeight: "700" }]}>{ticker}</Text>
                    <ChevronRightIcon size={11} color={colors.ink.subtle} />
                  </Pressable>
                ))}
              </ScrollView>
            </View>

            {kpiStats ? (
              <View testID="s05-kpi-matrix" style={[styles.insetSurface, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg }]}>
                <View style={styles.kpiMatrixRow}>
                  <KpiMatrixCell testID="s05-kpi-total" label="DN phân tích" value={kpiStats.totalDisplay} shareText={kpiStats.totalSub} shareRatio={kpiStats.totalShare} barTone="low" qoqDelta={kpiStats.totalQoq} higherIsBad={false} onPress={() => router.push("/(tabs)/screener" as Href)} />
                  <View style={[styles.verticalHairline, { backgroundColor: colors.border.default }]} />
                  <KpiMatrixCell testID="s05-kpi-distress" label="Vùng nguy cơ (Z″ < 1,1)" value={kpiStats.distressDisplay} shareText={kpiStats.distressSub} shareRatio={kpiStats.distressShare} barTone="high" qoqDelta={kpiStats.distressQoq} onPress={() => router.push("/(tabs)/screener?altman_zone=DISTRESS_ZONE" as Href)} />
                </View>
                <View style={[styles.horizontalHairline, { backgroundColor: colors.border.default }]} />
                <View style={styles.kpiMatrixRow}>
                  <KpiMatrixCell testID="s05-kpi-beneish" label="Nghi vấn LN (M-Score)" value={kpiStats.beneishDisplay} shareText={kpiStats.beneishSub} shareRatio={kpiStats.beneishShare} barTone="mid" qoqDelta={kpiStats.beneishQoq} onPress={() => router.push("/(tabs)/screener?beneish_flag=HIGH_MANIPULATION_RISK_SCREEN" as Href)} />
                  <View style={[styles.verticalHairline, { backgroundColor: colors.border.default }]} />
                  <KpiMatrixCell testID="s05-kpi-redflags" label="Cảnh báo ≥ 2 cờ đỏ" value={kpiStats.redFlagsDisplay} shareText={kpiStats.redFlagsSub} shareRatio={kpiStats.redFlagShare} barTone="high" qoqDelta={kpiStats.redFlagsQoq} onPress={() => router.push("/(tabs)/screener?min_red_flags=2" as Href)} />
                </View>
              </View>
            ) : null}

            {summary && healthSegments.length > 0 ? (
              <View testID="s05-health-ribbon-card" style={[styles.sectionCard, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing.semantic.cardPadding, gap: spacing[2] }]}>
                <View style={styles.sectionHeaderRow}>
                  <Text style={[typography.scale.cardTitle, { color: colors.ink.primary }]}>Phân bổ sức khỏe tài chính (Altman Z″)</Text>
                  <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary }]}>{`${formatIntegerVi(summary.total_issuers)} DN`}</Text>
                </View>
                <RiskDistributionBar testID="s05-health-distribution-bar" segments={healthSegments} total={summary.total_issuers} height={9} />
              </View>
            ) : null}

            <View style={[styles.sectionCard, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing.semantic.cardPadding, gap: spacing[2] }]}>
              <View style={{ gap: 2 }}>
                <Text style={[typography.scale.sectionTitle, { color: colors.ink.primary }]}>Bản đồ rủi ro ngành (ICB cấp 2)</Text>
                <Text style={[typography.scale.caption, { color: colors.ink.muted }]}>Chạm ngành để xem tóm tắt nợ vay & rủi ro, hoặc chạm lần 2 để sàng lọc</Text>
              </View>
              {summary && summary.sectors.length > 0 ? (
                <SectorHeatmapSvg sectors={summary.sectors} onSelectSector={handleSelectSector} />
              ) : (
                <EmptyState title="Chưa có phân bổ ngành" description="Chưa có dữ liệu nhóm ngành ICB cấp 2 trong kỳ này." />
              )}
            </View>

            <View style={{ gap: spacing[2] }}>
              <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
                <Text style={[typography.scale.sectionTitle, { color: colors.ink.primary, flex: 1 }]}>Nhịp biến động rủi ro</Text>
                <Button testID="s05-changes-see-all" title="Xem tất cả" variant="ghost" size="sm" onPress={() => router.push((feedTab === "watchlist" ? "/(tabs)/watchlist" : "/(tabs)/screener") as Href)} />
              </View>

              <SegmentedTabs testID="s05-feed-tabs" options={feedTabOptions} value={feedTab} onChange={setFeedTab} />

              {feedTab === "market" ? (
                <>
                  <SegmentedTabs testID="s05-changes-filter-tabs" options={CHANGES_FILTER_OPTIONS} value={changesFilter} onChange={setChangesFilter} />
                  {marketChangesQuery.isLoading && !marketChangesQuery.data && allChanges.length === 0 ? (
                    <View style={{ gap: spacing[2] }}><SkeletonShimmer height={88} /><SkeletonShimmer height={88} /></View>
                  ) : marketChangesQuery.isError && allChanges.length === 0 ? (
                    <ErrorRetry testID="s05-changes-error" title="Không thể tải biến động thị trường" message={marketChangesQuery.error?.message ?? "Vui lòng thử lại."} onRetry={() => { void marketChangesQuery.refetch(); }} />
                  ) : !marketChangesQuery.data && allChanges.length === 0 && marketChangesQuery.fetchStatus === "paused" ? (
                    <ErrorRetry testID="s05-changes-offline" title="Đang ngoại tuyến" message="Chưa thể tải biến động thị trường mới khi thiết bị mất kết nối." onRetry={() => { void marketChangesQuery.refetch(); }} />
                  ) : visibleChanges.length === 0 ? (
                    <EmptyState testID="s05-changes-empty" title="Chưa ghi nhận biến động nổi bật" description="Không có doanh nghiệp nào khớp bộ lọc biến động giữa hai kỳ liền kề." />
                  ) : (
                    <View style={[styles.insetSurface, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg }]}>
                      {visibleChanges.map((item, idx) => (
                        <MarketChangeRow key={item.issuer_id} item={item} showTopDivider={idx > 0} onPress={handleOpenCompany} />
                      ))}
                    </View>
                  )}
                </>
              ) : watchlistTickers.length === 0 ? (
                <EmptyState testID="s05-watchlist-pulse-empty" title="Chưa có doanh nghiệp theo dõi" description="Thêm mã cổ phiếu vào danh sách theo dõi để giám sát biến động xác suất kiệt quệ và cờ đỏ tại đây." actionLabel="Mở danh sách theo dõi" onAction={() => router.push("/(tabs)/watchlist" as Href)} />
              ) : watchlistChangesQuery.isLoading && watchlistItems.length === 0 ? (
                <View style={{ gap: spacing[2] }}><SkeletonShimmer height={88} /><SkeletonShimmer height={88} /></View>
              ) : watchlistChangesQuery.isError && watchlistItems.length === 0 ? (
                <ErrorRetry testID="s05-watchlist-pulse-error" title="Không thể tải biến động danh sách theo dõi" message={watchlistChangesQuery.error?.message ?? "Vui lòng thử lại."} onRetry={() => { void watchlistChangesQuery.refetch(); }} />
              ) : watchlistItems.length === 0 ? (
                <EmptyState testID="s05-watchlist-pulse-no-changes" title="Danh sách theo dõi ổn định" description="Chưa ghi nhận biến động rủi ro nổi bật cho các mã đang theo dõi trong kỳ mới." />
              ) : (
                <View testID="s05-watchlist-pulse-list" style={[styles.insetSurface, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg }]}>
                  {watchlistItems.slice(0, MAX_FEED_ITEMS).map((item, idx) => (
                    <MarketChangeRow key={item.issuer_id} item={item} showTopDivider={idx > 0} onPress={handleOpenCompany} />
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
  flexOne: { flex: 1, minWidth: 0 },
  headerTopRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  compactActions: { flexDirection: "row", alignItems: "center", flexShrink: 0 },
  compactActionPill: { minHeight: 34, borderWidth: 1, alignItems: "center", justifyContent: "center" },
  quickStripContent: { flexDirection: "row", alignItems: "center", paddingVertical: 2 },
  quickTickerPill: { minHeight: 32, borderWidth: 1, flexDirection: "row", alignItems: "center", justifyContent: "center" },
  insetSurface: { borderWidth: 1, borderCurve: "continuous", overflow: "hidden" },
  kpiMatrixRow: { flexDirection: "row", alignItems: "stretch" },
  kpiCell: { flex: 1, minWidth: 0, minHeight: 86, justifyContent: "space-between" },
  kpiCellTopRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 4 },
  kpiValueLine: { flexDirection: "row", alignItems: "baseline", justifyContent: "space-between", gap: 4 },
  kpiShareTrack: { width: "100%", height: 3, overflow: "hidden" },
  kpiShareFill: { height: "100%" },
  verticalHairline: { width: StyleSheet.hairlineWidth },
  horizontalHairline: { height: StyleSheet.hairlineWidth, width: "100%" },
  sectionCard: { borderWidth: 1, borderCurve: "continuous" },
  sectionHeaderRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  changeRow: { minHeight: 68 },
  changeTopRow: { flexDirection: "row", alignItems: "flex-start", justifyContent: "space-between" },
  changeIdentity: { flex: 1, flexShrink: 1, minWidth: 0 },
  tickerLine: { flexDirection: "row", alignItems: "baseline" },
  changeTierWrap: { flexDirection: "row", alignItems: "center", flexShrink: 0 },
  pdValueRow: { flexDirection: "row", alignItems: "baseline", flexWrap: "wrap" },
  pillsWrap: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  miniBadge: { flexDirection: "row", alignItems: "center", paddingVertical: 2, borderCurve: "continuous" },
});
