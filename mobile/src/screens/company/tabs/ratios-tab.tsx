import React, { useMemo, useState } from "react";
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  useWindowDimensions,
} from "react-native";

import type {
  BenchmarkSummaryItem,
  CompanyBenchmarksResponse,
  CompanyBenchmarksSummaryResponse,
  SourceDrawerRequest,
} from "@/api/queries/company";
import {
  formatNegativeEquityLabel,
  isTt99BridgeActive,
  sanitizeTextVi,
} from "@/compliance/legal";
import {
  getCatalogRatioLabelVi,
  getRatioStatusFlagMetaVi,
  isCatalogRatioName,
} from "@/compliance/ratio-lineage-catalog";
import {
  ChevronRightIcon,
  CloseIcon,
  EmptyState,
  ErrorRetry,
  NegativeEquityNote,
  SearchIcon,
  SkeletonShimmer,
  TT99WarningBanner,
} from "@/components";
import { PeerBandHistorySvg } from "@/components/charts/peer-band-history-svg";
import { PeerBandSvg } from "@/components/charts/peer-band-svg";
import {
  PentagonRadarSvg,
  computePentagonPillarScores,
  normalizeRadarPercentile,
} from "@/components/charts/pentagon-radar-svg";
import { SectorBoxPlotSvg } from "@/components/charts/sector-boxplot-svg";
import { SparklineSvg } from "@/components/charts/sparkline-svg";
import { PercentileBar } from "@/components/finance-visuals";
import type { PeriodType } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatRatioByTypeVi,
  normalizeSearchText,
} from "@/utils/format-vn";
import { DuPontCard, type DuPontPoint } from "./dupont-card";

type RatioFilterGroup =
  | "ALL"
  | "PROFITABILITY"
  | "LIQUIDITY"
  | "LEVERAGE"
  | "EFFICIENCY_CF"
  | "GROWTH_QUALITY";

type RatioSortMode = "group" | "value" | "percentile";
type BenchmarkChartMode = "history" | "boxplot";

const FILTER_GROUPS: readonly {
  readonly key: RatioFilterGroup;
  readonly label: string;
  readonly categories: readonly BenchmarkSummaryItem["category"][];
}[] = [
  { key: "ALL", label: "Tất cả", categories: [] },
  { key: "PROFITABILITY", label: "Sinh lời", categories: ["PROFITABILITY"] },
  { key: "LIQUIDITY", label: "Thanh khoản", categories: ["LIQUIDITY"] },
  { key: "LEVERAGE", label: "An toàn nợ", categories: ["LEVERAGE"] },
  { key: "EFFICIENCY_CF", label: "Hiệu quả & CF", categories: ["EFFICIENCY", "CASH_FLOW"] },
  { key: "GROWTH_QUALITY", label: "Tăng trưởng & CL", categories: ["GROWTH", "FORENSIC"] },
];

const SORT_OPTIONS: readonly { readonly key: RatioSortMode; readonly label: string }[] = [
  { key: "group", label: "Nhóm" },
  { key: "value", label: "Giá trị" },
  { key: "percentile", label: "Phân vị" },
];

export interface RatiosTabProps {
  readonly ticker: string;
  readonly data?: CompanyBenchmarksSummaryResponse;
  readonly dupontSeries?: readonly DuPontPoint[];
  readonly ratiosTable?: readonly Record<string, unknown>[];
  readonly latestRatioRow: Record<string, unknown> | null;
  readonly periodType: PeriodType;
  readonly periodEndDate?: string | null;
  readonly statusFlag?: string | null;
  readonly latestTaxonomyVersion?: string | null;
  readonly hideTt99Banner?: boolean;
  readonly showAllRatios?: boolean;
  readonly onChangeShowAllRatios?: (next: boolean) => void;
  readonly benchmarksData?: CompanyBenchmarksResponse | null;
  readonly benchmarksLoading?: boolean;
  readonly selectedBenchmarkMetric?: string;
  readonly onSelectBenchmarkMetric?: (metric: string) => void;
  readonly onOpenPeerTicker?: (ticker: string) => void;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
}

function readRowString(row: Record<string, unknown> | null, field: string): string | null {
  if (!row) return null;
  const val = row[field];
  return typeof val === "string" && val.trim().length > 0 ? val : null;
}

function formatPeerCohortCaption(items: readonly BenchmarkSummaryItem[]): string | null {
  const sample = items.find((i) => i.peer_count > 0 || i.peer_group_level);
  if (!sample) return null;
  const n = sample.peer_count > 0 ? `${formatIntegerVi(sample.peer_count)} DN` : "";
  if (sample.peer_group_level === "ICB_LEVEL_3") return n ? `Nhóm ngành ICB cấp 3 · ${n}` : "Nhóm ngành ICB cấp 3";
  if (sample.peer_group_level === "ICB_LEVEL_2") return n ? `Nhóm ngành ICB cấp 2 · ${n}` : "Nhóm ngành ICB cấp 2";
  if (sample.peer_group_level === "REGIME_FALLBACK") return n ? `Toàn thị trường cùng chuẩn mực · ${n}` : "Toàn thị trường cùng chuẩn mực";
  return n ? `Đối chiếu ngành · ${n}` : null;
}

function resolveSparklineTone(item: BenchmarkSummaryItem): "brand" | "low" | "mid" | "high" {
  const norm = normalizeRadarPercentile(item.percentile_rank, item.direction);
  if (norm === null) return "brand";
  return norm >= 65 ? "low" : norm >= 35 ? "mid" : "high";
}

export function RatiosTab({
  ticker,
  data,
  dupontSeries = [],
  ratiosTable,
  latestRatioRow,
  periodType,
  periodEndDate,
  statusFlag,
  latestTaxonomyVersion,
  hideTt99Banner = false,
  showAllRatios = false,
  onChangeShowAllRatios,
  benchmarksData,
  benchmarksLoading = false,
  selectedBenchmarkMetric,
  onSelectBenchmarkMetric,
  onOpenPeerTicker,
  isLoading,
  isError,
  errorMessage,
  onRetry,
  onOpenSource,
}: RatiosTabProps): React.ReactElement {
  const { width: windowWidth } = useWindowDimensions();
  const { colors, platform, radius, spacing, typography } = useTheme();
  const [activeGroup, setActiveGroup] = useState<RatioFilterGroup>("ALL");
  const [searchQuery, setSearchQuery] = useState("");
  const [sortMode, setSortMode] = useState<RatioSortMode>("group");
  const [benchChartMode, setBenchChartMode] = useState<BenchmarkChartMode>("history");
  const [localSelectedMetric, setLocalSelectedMetric] = useState<string>("roe_total");

  const txt = useMemo(
    () => ({
      section: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "600" as const },
      body: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize },
      bodySemi: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, fontWeight: "600" as const },
      cap: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize },
      capSemi: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" as const },
      monoCell: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoCell.fontSize, fontWeight: "700" as const },
    }),
    [typography],
  );

  const cardSurface = useMemo(
    () => [
      styles.card,
      {
        backgroundColor: colors.surface.surface,
        borderColor: colors.border.default,
        borderRadius: radius.lg,
        padding: spacing.semantic.cardPadding,
        gap: spacing[2],
      },
    ],
    [colors, radius.lg, spacing],
  );

  const peerBandWidth = useMemo(() => {
    const gutter =
      windowWidth <= platform.breakpoints.compactPhone + 8
        ? spacing.semantic.gutterCompact375
        : spacing.semantic.gutterStandard390;
    return Math.max(
      160,
      Math.floor(windowWidth - gutter * 2 - spacing.semantic.cardPadding * 2 - spacing["2_5"] * 2 - 4),
    );
  }, [platform.breakpoints.compactPhone, spacing, windowWidth]);

  const items = useMemo(() => data?.items ?? [], [data?.items]);
  const summaryPeriodEndDate =
    data?.period_end_date ?? readRowString(latestRatioRow, "period_end_date") ?? periodEndDate ?? undefined;

  const activeBenchmarkMetric = selectedBenchmarkMetric ?? benchmarksData?.metric_name ?? localSelectedMetric;
  const handleSelectMetric = (metric: string) => {
    setLocalSelectedMetric(metric);
    onSelectBenchmarkMetric?.(metric);
  };

  const activeBenchmarkMeta = useMemo(() => {
    const found = items.find((i) => i.metric_name === activeBenchmarkMetric);
    return {
      label: found ? sanitizeTextVi(found.display_name_vn, getCatalogRatioLabelVi(found.metric_name)) : getCatalogRatioLabelVi(activeBenchmarkMetric),
      formatType: found?.format_type ?? "PERCENT",
    };
  }, [activeBenchmarkMetric, items]);

  const quickFocusMetrics = useMemo(() => items.slice(0, 6), [items]);
  const showBenchmarkCard = Boolean(benchmarksData || benchmarksLoading || onSelectBenchmarkMetric);

  const hasMixedRowFlag = useMemo(
    () => Boolean(latestRatioRow && Object.entries(latestRatioRow).some(([k, v]) => k.endsWith("_flag") && v === "MIXED_TAXONOMY")),
    [latestRatioRow],
  );

  const tt99BridgeActive = useMemo(() => {
    const periods = [...(latestTaxonomyVersion ? [{ taxonomy_version: latestTaxonomyVersion }] : []), ...dupontSeries];
    return isTt99BridgeActive(periods, null, hasMixedRowFlag ? "MIXED_TAXONOMY" : statusFlag ?? null);
  }, [dupontSeries, hasMixedRowFlag, latestTaxonomyVersion, statusFlag]);

  const negativeEquityFlag = useMemo(() => {
    const flags = [
      readRowString(latestRatioRow, "roe_total_flag"),
      readRowString(latestRatioRow, "roe_parent_flag"),
      readRowString(latestRatioRow, "debt_to_equity_flag"),
      readRowString(latestRatioRow, "net_debt_to_equity_flag"),
    ];
    return flags.find((f) => Boolean(formatNegativeEquityLabel(f))) ?? null;
  }, [latestRatioRow]);

  const pillarScores = useMemo(() => computePentagonPillarScores(items), [items]);
  const radarSeries = useMemo(
    () => [{ id: ticker, label: ticker, values: pillarScores.map((p) => p.score) }],
    [pillarScores, ticker],
  );
  const peerCohortCaption = useMemo(() => formatPeerCohortCaption(items), [items]);

  const filteredItems = useMemo(() => {
    const q = normalizeSearchText(searchQuery);
    const groupDef = FILTER_GROUPS.find((g) => g.key === activeGroup);
    const catSet = activeGroup !== "ALL" && groupDef ? new Set(groupDef.categories) : null;
    const narrowed = items.filter((item) => {
      if (catSet && !catSet.has(item.category)) return false;
      if (!q) return true;
      return normalizeSearchText(item.display_name_vn).includes(q) || normalizeSearchText(item.metric_name).includes(q);
    });
    if (sortMode === "group") return narrowed;
    return [...narrowed].sort((a, b) => {
      const av = sortMode === "value" ? a.company_value ?? null : normalizeRadarPercentile(a.percentile_rank, a.direction);
      const bv = sortMode === "value" ? b.company_value ?? null : normalizeRadarPercentile(b.percentile_rank, b.direction);
      if (av === null && bv === null) return 0;
      if (av === null) return 1;
      if (bv === null) return -1;
      return bv - av;
    });
  }, [activeGroup, items, searchQuery, sortMode]);

  return (
    <View testID="s08-ratios-panel" style={{ gap: spacing[3] }}>
      {!hideTt99Banner ? <TT99WarningBanner testID="s10-tt99-warning-banner" visible={tt99BridgeActive} /> : null}
      {negativeEquityFlag ? <NegativeEquityNote flag={negativeEquityFlag} metricName="ROE / Đòn bẩy" /> : null}

      {/* 1. 5-Pillar Pentagon Radar */}
      <View testID="s10-radar-card" style={cardSurface}>
        <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
          <Text style={[txt.section, { color: colors.ink.primary, flex: 1 }]}>Hồ sơ sức khỏe 5 trụ cột</Text>
          {peerCohortCaption ? (
            <Text maxFontSizeMultiplier={1.5} style={[txt.cap, { color: colors.ink.muted }]}>{peerCohortCaption}</Text>
          ) : null}
        </View>
        {isLoading && !data ? <SkeletonShimmer height={210} /> : <PentagonRadarSvg testID="s10-pentagon-radar" series={radarSeries} />}
      </View>

      {/* 2. Interactive Metric Benchmark Card */}
      {showBenchmarkCard ? (
        <View testID="s10-benchmark-card" style={cardSurface}>
          <View style={{ gap: 2 }}>
            <Text numberOfLines={2} style={[txt.section, { color: colors.ink.primary }]}>{activeBenchmarkMeta.label}</Text>
            <Text style={[txt.cap, { color: colors.ink.muted }]}>So sánh chuỗi lịch sử và phân phối doanh nghiệp cùng ngành</Text>
          </View>

          {quickFocusMetrics.length > 0 ? (
            <ScrollView
              horizontal
              keyboardShouldPersistTaps="handled"
              showsHorizontalScrollIndicator={false}
              style={{ flexGrow: 0, flexShrink: 0 }}
              contentContainerStyle={{ gap: spacing["1_5"], alignItems: "center", paddingVertical: 2 }}
            >
              {quickFocusMetrics.map((m) => {
                const selected = m.metric_name === activeBenchmarkMetric;
                const shortTitle = sanitizeTextVi(m.display_name_vn, getCatalogRatioLabelVi(m.metric_name));
                return (
                  <Pressable
                    key={m.metric_name}
                    testID={`s10-bench-pill-${m.metric_name}`}
                    onPress={() => handleSelectMetric(m.metric_name)}
                    accessibilityRole="button"
                    accessibilityLabel={`Xem biểu đồ đối chiếu ${shortTitle}`}
                    accessibilityState={{ selected }}
                    style={[
                      styles.chip,
                      {
                        backgroundColor: selected ? colors.brand.accentSoft : colors.surface.surfaceMuted,
                        borderColor: selected ? colors.brand.accentInk : colors.border.default,
                        borderRadius: radius.pill,
                        paddingHorizontal: spacing["2_5"],
                        paddingVertical: 5,
                      },
                    ]}
                  >
                    <Text maxFontSizeMultiplier={1.4} numberOfLines={1} style={[txt.capSemi, { color: selected ? colors.brand.accentInk : colors.ink.muted, maxWidth: 140 }]}>
                      {shortTitle}
                    </Text>
                  </Pressable>
                );
              })}
            </ScrollView>
          ) : null}

          <View style={[styles.segmentedRow, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md }]}>
            {(
              [
                { key: "history", label: "Dải lịch sử P25–P75", a11y: "Xem dải lịch sử P25 đến P75" },
                { key: "boxplot", label: "Phân phối ngành", a11y: "Xem phân phối ngành Box Plot và xếp hạng" },
              ] as const
            ).map((tab) => {
              const active = benchChartMode === tab.key;
              return (
                <Pressable
                  key={tab.key}
                  testID={`s10-bench-mode-${tab.key}`}
                  onPress={() => setBenchChartMode(tab.key)}
                  accessibilityRole="tab"
                  accessibilityLabel={tab.a11y}
                  accessibilityState={{ selected: active }}
                  style={[styles.segmentHalfBtn, { backgroundColor: active ? colors.brand.primary : "transparent", borderRadius: radius.sm }]}
                >
                  <Text maxFontSizeMultiplier={1.4} style={[txt.capSemi, { color: active ? colors.brand.primaryForeground : colors.ink.muted }]}>
                    {tab.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>

          {benchmarksLoading && !benchmarksData ? (
            <SkeletonShimmer height={190} />
          ) : !benchmarksData ? (
            <Text style={[txt.body, { color: colors.ink.muted }]}>
              Chọn một chỉ số để tải dữ liệu đối chiếu chi tiết theo nhóm ngành.
            </Text>
          ) : benchChartMode === "history" ? (
            <PeerBandHistorySvg
              testID="s10-peer-band-history"
              ticker={ticker}
              metricLabel={activeBenchmarkMeta.label}
              formatType={activeBenchmarkMeta.formatType}
              periodType={benchmarksData.period_type ?? periodType}
              history={benchmarksData.history ?? []}
            />
          ) : (
            <SectorBoxPlotSvg
              testID="s10-sector-boxplot"
              ticker={ticker}
              metricLabel={activeBenchmarkMeta.label}
              formatType={activeBenchmarkMeta.formatType}
              companyValue={benchmarksData.company_value}
              peerP25={benchmarksData.peer_p25}
              peerMedian={benchmarksData.peer_median}
              peerP75={benchmarksData.peer_p75}
              peerRanking={benchmarksData.peer_ranking ?? []}
              peerGroupLevel={benchmarksData.peer_group_level}
              peerCount={benchmarksData.peer_count}
              onOpenPeerTicker={onOpenPeerTicker}
            />
          )}
        </View>
      ) : null}

      {/* 3. DuPont 5-Factor Decomposition */}
      <DuPontCard
        ticker={ticker}
        dupontSeries={dupontSeries}
        ratiosTable={ratiosTable}
        latestRatioRow={latestRatioRow}
        periodType={periodType}
        periodEndDate={periodEndDate}
        fallbackPeriodEndDate={summaryPeriodEndDate}
        latestTaxonomyVersion={latestTaxonomyVersion}
        onOpenSource={onOpenSource}
      />

      {/* 4. Inset-Grouped Peer Benchmark Ratios List */}
      {isLoading && !data ? (
        <SkeletonShimmer height={180} />
      ) : isError && !data ? (
        <ErrorRetry message={errorMessage ?? "Không thể tải chỉ số ngành."} onRetry={onRetry} />
      ) : items.length === 0 ? (
        <EmptyState title="Chưa có dữ liệu tỷ số" description="Chưa có dữ liệu đối chiếu tỷ số ngành cho kỳ báo cáo đã chọn." />
      ) : (
        <View testID="s10-ratios-list-card" style={cardSurface}>
          <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
            <Text style={[txt.section, { color: colors.ink.primary, flex: 1, minWidth: 160 }]}>
              Đối chiếu tỷ số với dải ngành (P25–P75)
            </Text>
            {onChangeShowAllRatios ? (
              <View style={[styles.modeToggleWrap, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md }]}>
                <Pressable
                  testID="s10-scope-core"
                  onPress={() => onChangeShowAllRatios(false)}
                  accessibilityRole="button"
                  accessibilityLabel="Hiển thị nhóm tỷ số cốt lõi"
                  accessibilityState={{ selected: !showAllRatios }}
                  style={[styles.modeBtn, { backgroundColor: !showAllRatios ? colors.brand.primary : "transparent", borderRadius: radius.sm }]}
                >
                  <Text maxFontSizeMultiplier={1.4} style={[txt.capSemi, { color: !showAllRatios ? colors.brand.primaryForeground : colors.ink.muted }]}>Cốt lõi</Text>
                </Pressable>
                <Pressable
                  testID="s10-scope-all"
                  onPress={() => onChangeShowAllRatios(true)}
                  accessibilityRole="button"
                  accessibilityLabel="Hiển thị tất cả tỷ số"
                  accessibilityState={{ selected: showAllRatios }}
                  style={[styles.modeBtn, { backgroundColor: showAllRatios ? colors.brand.primary : "transparent", borderRadius: radius.sm }]}
                >
                  <Text maxFontSizeMultiplier={1.4} style={[txt.capSemi, { color: showAllRatios ? colors.brand.primaryForeground : colors.ink.muted }]}>Tất cả</Text>
                </Pressable>
              </View>
            ) : null}
          </View>

          <View style={[styles.searchSortRow, { gap: spacing[2] }]}>
            <View style={[styles.searchWrap, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, paddingHorizontal: spacing[2] }]}>
              <SearchIcon size={14} color={colors.ink.subtle} />
              <TextInput
                testID="s10-ratio-search-input"
                value={searchQuery}
                onChangeText={setSearchQuery}
                placeholder="Tìm chỉ số..."
                placeholderTextColor={colors.ink.subtle}
                accessibilityLabel="Tìm kiếm tỷ số tài chính"
                style={[styles.searchInput, txt.cap, { color: colors.ink.primary }]}
              />
              {searchQuery.length > 0 ? (
                <Pressable testID="s10-ratio-search-clear" onPress={() => setSearchQuery("")} hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }} accessibilityRole="button" accessibilityLabel="Xóa từ khóa tìm kiếm tỷ số">
                  <CloseIcon size={13} color={colors.ink.subtle} />
                </Pressable>
              ) : null}
            </View>

            <View style={[styles.modeToggleWrap, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md }]}>
              {SORT_OPTIONS.map((opt) => {
                const selected = sortMode === opt.key;
                return (
                  <Pressable
                    key={opt.key}
                    testID={`s10-sort-${opt.key}`}
                    onPress={() => setSortMode(opt.key)}
                    accessibilityRole="button"
                    accessibilityLabel={`Sắp xếp tỷ số theo ${opt.label}`}
                    accessibilityState={{ selected }}
                    style={[styles.modeBtn, { backgroundColor: selected ? colors.brand.primary : "transparent", borderRadius: radius.sm }]}
                  >
                    <Text maxFontSizeMultiplier={1.35} style={[txt.capSemi, { color: selected ? colors.brand.primaryForeground : colors.ink.muted }]}>
                      {opt.label}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
          </View>

          <ScrollView horizontal keyboardShouldPersistTaps="handled" showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: spacing["1_5"] }}>
            {FILTER_GROUPS.map((group) => {
              const selected = activeGroup === group.key;
              return (
                <Pressable
                  key={group.key}
                  testID={`s10-filter-${group.key}`}
                  onPress={() => setActiveGroup(group.key)}
                  accessibilityRole="button"
                  accessibilityLabel={`Lọc nhóm tỷ số ${group.label}`}
                  accessibilityState={{ selected }}
                  style={[
                    styles.chip,
                    {
                      backgroundColor: selected ? colors.brand.accentSoft : colors.surface.surfaceMuted,
                      borderColor: selected ? colors.brand.accentInk : colors.border.default,
                      borderRadius: radius.pill,
                      paddingHorizontal: spacing["2_5"],
                      paddingVertical: 5,
                    },
                  ]}
                >
                  <Text maxFontSizeMultiplier={1.5} style={[txt.capSemi, { color: selected ? colors.brand.accentInk : colors.ink.muted }]}>
                    {group.label}
                  </Text>
                </Pressable>
              );
            })}
          </ScrollView>

          {filteredItems.length === 0 ? (
            <Text style={[txt.body, { color: colors.ink.muted }]}>
              Chưa có tỷ số phù hợp với bộ lọc hoặc từ khóa tìm kiếm.
            </Text>
          ) : (
            <View style={[styles.insetGroup, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md }]}>
              {filteredItems.map((item, idx) => {
                const isLast = idx === filteredItems.length - 1;
                const rawFlag = readRowString(latestRatioRow, `${item.metric_name}_flag`);
                const formatted = formatNegativeEquityLabel(rawFlag) ?? formatRatioByTypeVi(item.company_value, item.format_type);
                const canInspect = isCatalogRatioName(item.metric_name);
                const flagMeta = rawFlag && rawFlag !== "VALID" ? getRatioStatusFlagMetaVi(rawFlag) : null;
                const labelVi = sanitizeTextVi(item.display_name_vn, getCatalogRatioLabelVi(item.metric_name));
                const sparkPts = (item.sparkline ?? []).slice(-8);
                const hasSpark = sparkPts.some((v) => typeof v === "number" && Number.isFinite(v));
                const isFocused = showBenchmarkCard && item.metric_name === activeBenchmarkMetric;

                return (
                  <View
                    key={item.metric_name}
                    style={{
                      borderBottomColor: colors.border.default,
                      borderBottomWidth: isLast ? 0 : StyleSheet.hairlineWidth,
                      backgroundColor: isFocused ? colors.brand.accentSoft : "transparent",
                    }}
                  >
                    <Pressable
                      testID={`s08-ratio-row-${item.metric_name}`}
                      disabled={!canInspect}
                      onPress={() => {
                        if (canInspect) {
                          onOpenSource({
                            kind: "ratio",
                            ratioName: item.metric_name,
                            ticker,
                            periodEndDate: summaryPeriodEndDate,
                            labelVi: item.display_name_vn,
                            displayValue: formatted,
                            formatType: item.format_type,
                          });
                        }
                      }}
                      accessibilityRole="button"
                      accessibilityLabel={`${labelVi}: ${formatted}`}
                      style={({ pressed }) => ({
                        backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                        paddingHorizontal: spacing["2_5"],
                        paddingTop: spacing["2_5"],
                        paddingBottom: onSelectBenchmarkMetric ? spacing["1_5"] : spacing["2_5"],
                        gap: spacing["1_5"],
                      })}
                    >
                      <View style={[styles.rowBetween, { gap: spacing[2] }]}>
                        <Text style={[txt.bodySemi, styles.flexOne, { color: colors.ink.primary }]}>{labelVi}</Text>
                        <Text selectable style={[txt.monoCell, { color: colors.ink.primary }]}>{formatted}</Text>
                        <ChevronRightIcon size={15} color={colors.ink.subtle} />
                      </View>

                      <View style={[styles.rowBetween, { gap: spacing[2] }]}>
                        <PercentileBar
                          testID={`s10-percentile-${item.metric_name}`}
                          percentile={item.percentile_rank}
                          direction={item.direction}
                          peerCount={item.peer_count}
                          lowSample={item.peer_group_level === "REGIME_FALLBACK"}
                          width={72}
                        />
                        {hasSpark ? (
                          <SparklineSvg
                            testID={`s10-sparkline-${item.metric_name}`}
                            points={sparkPts}
                            width={68}
                            height={22}
                            tone={resolveSparklineTone(item)}
                            strokeWidth={1.6}
                            showArea={false}
                            showEndDot
                            accessibilityLabel={`Xu hướng 8 kỳ của ${labelVi}`}
                          />
                        ) : null}
                      </View>

                      <PeerBandSvg
                        testID={`s10-peer-band-${item.metric_name}`}
                        metricLabel={labelVi}
                        companyValue={item.company_value}
                        peerP25={item.peer_p25}
                        peerMedian={item.peer_median}
                        peerP75={item.peer_p75}
                        formatType={item.format_type}
                        direction={item.direction}
                        percentileRank={item.percentile_rank}
                        negativeEquityFlag={rawFlag}
                        width={peerBandWidth}
                      />

                      <View style={[styles.rowBetweenWrap, { gap: spacing[2] }]}>
                        <Text maxFontSizeMultiplier={1.5} style={[txt.cap, TABULAR_NUMS_STYLE, { color: colors.ink.muted }]}>
                          {`P25 ${formatRatioByTypeVi(item.peer_p25, item.format_type)} · TV ${formatRatioByTypeVi(item.peer_median, item.format_type)} · P75 ${formatRatioByTypeVi(item.peer_p75, item.format_type)}`}
                        </Text>
                        {flagMeta ? (
                          <Text maxFontSizeMultiplier={1.4} style={[txt.capSemi, { color: flagMeta.tone === "high" ? colors.risk.high : flagMeta.tone === "mid" ? colors.risk.mid : colors.ink.muted }]}>
                            {flagMeta.label}
                          </Text>
                        ) : null}
                      </View>
                    </Pressable>

                    {onSelectBenchmarkMetric ? (
                      <View style={[styles.rowActionFooter, { paddingHorizontal: spacing["2_5"], paddingBottom: spacing[2] }]}>
                        <Pressable
                          testID={`s10-focus-metric-${item.metric_name}`}
                          onPress={() => handleSelectMetric(item.metric_name)}
                          hitSlop={{ top: 6, bottom: 6, left: 6, right: 6 }}
                          accessibilityRole="button"
                          accessibilityLabel={`Hiển thị biểu đồ đối chiếu ngành cho ${labelVi}`}
                          style={({ pressed }) => [
                            styles.chartChipBtn,
                            {
                              backgroundColor: isFocused ? colors.brand.primary : pressed ? colors.surface.surfaceHover : colors.surface.surface,
                              borderColor: isFocused ? colors.brand.primary : colors.border.default,
                              borderRadius: radius.pill,
                              paddingHorizontal: spacing[2],
                              paddingVertical: 3,
                            },
                          ]}
                        >
                          <Text maxFontSizeMultiplier={1.4} style={[txt.capSemi, { color: isFocused ? colors.brand.primaryForeground : colors.brand.accentInk }]}>
                            {isFocused ? "Đang xem biểu đồ" : "Biểu đồ"}
                          </Text>
                        </Pressable>
                      </View>
                    ) : null}
                  </View>
                );
              })}
            </View>
          )}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  sectionHeaderRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" },
  chip: { borderWidth: 1, borderCurve: "continuous" },
  segmentedRow: { flexDirection: "row", borderWidth: 1, padding: 2, gap: 2, borderCurve: "continuous" },
  segmentHalfBtn: { flex: 1, alignItems: "center", justifyContent: "center", paddingVertical: 6, paddingHorizontal: 8 },
  modeToggleWrap: { flexDirection: "row", borderWidth: 1, padding: 2, gap: 2, borderCurve: "continuous" },
  modeBtn: { paddingHorizontal: 8, paddingVertical: 4 },
  searchSortRow: { flexDirection: "row", alignItems: "center", flexWrap: "wrap" },
  searchWrap: { flex: 1, minWidth: 140, flexDirection: "row", alignItems: "center", gap: 6, borderWidth: 1, minHeight: 34, borderCurve: "continuous" },
  searchInput: { flex: 1, paddingVertical: 4 },
  insetGroup: { borderCurve: "continuous", overflow: "hidden" },
  rowBetween: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  rowBetweenWrap: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" },
  rowActionFooter: { flexDirection: "row", justifyContent: "flex-end" },
  chartChipBtn: { borderWidth: 1, borderCurve: "continuous" },
});
