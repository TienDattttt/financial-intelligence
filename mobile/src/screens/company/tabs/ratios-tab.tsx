import React, { useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import type {
  BenchmarkSummaryItem,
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
  EmptyState,
  ErrorRetry,
  NegativeEquityNote,
  SkeletonShimmer,
  TT99WarningBanner,
} from "@/components";
import { PeerBandSvg } from "@/components/charts/peer-band-svg";
import {
  PentagonRadarSvg,
  computePentagonPillarScores,
} from "@/components/charts/pentagon-radar-svg";
import type { PeriodType } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatRatioByTypeVi,
} from "@/utils/format-vn";
import { DuPontCard, type DuPontPoint } from "./dupont-card";

type RatioFilterGroup =
  | "ALL"
  | "PROFITABILITY"
  | "LIQUIDITY"
  | "LEVERAGE"
  | "EFFICIENCY"
  | "CASH_FLOW_QUALITY";

const FILTER_GROUPS: readonly {
  readonly key: RatioFilterGroup;
  readonly label: string;
  readonly categories: readonly BenchmarkSummaryItem["category"][];
}[] = [
  { key: "ALL", label: "Tất cả", categories: [] },
  { key: "PROFITABILITY", label: "Sinh lời", categories: ["PROFITABILITY"] },
  { key: "LIQUIDITY", label: "Thanh khoản", categories: ["LIQUIDITY"] },
  { key: "LEVERAGE", label: "Đòn bẩy", categories: ["LEVERAGE"] },
  { key: "EFFICIENCY", label: "Hiệu quả", categories: ["EFFICIENCY", "GROWTH"] },
  {
    key: "CASH_FLOW_QUALITY",
    label: "Dòng tiền & CL",
    categories: ["CASH_FLOW", "FORENSIC"],
  },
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
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
}

function readRowString(
  row: Record<string, unknown> | null,
  field: string,
): string | null {
  if (!row) return null;
  const val = row[field];
  return typeof val === "string" && val.trim().length > 0 ? val : null;
}

function formatPeerCohortCaption(items: readonly BenchmarkSummaryItem[]): string | null {
  const sample = items.find((i) => i.peer_count > 0 || i.peer_group_level);
  if (!sample) return null;
  const countText = sample.peer_count > 0 ? `${formatIntegerVi(sample.peer_count)} DN` : "";
  if (sample.peer_group_level === "ICB_LEVEL_3") {
    return countText ? `Nhóm ngành ICB cấp 3 · ${countText}` : "Nhóm ngành ICB cấp 3";
  }
  if (sample.peer_group_level === "ICB_LEVEL_2") {
    return countText ? `Nhóm ngành ICB cấp 2 · ${countText}` : "Nhóm ngành ICB cấp 2";
  }
  if (sample.peer_group_level === "REGIME_FALLBACK") {
    return countText
      ? `Toàn thị trường cùng chuẩn mực · ${countText}`
      : "Toàn thị trường cùng chuẩn mực";
  }
  return countText ? `Đối chiếu ngành · ${countText}` : null;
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
  isLoading,
  isError,
  errorMessage,
  onRetry,
  onOpenSource,
}: RatiosTabProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [activeGroup, setActiveGroup] = useState<RatioFilterGroup>("ALL");

  const items = useMemo(() => data?.items ?? [], [data?.items]);
  const summaryPeriodEndDate =
    data?.period_end_date ??
    readRowString(latestRatioRow, "period_end_date") ??
    periodEndDate ??
    undefined;

  const hasMixedRowFlag = useMemo(() => {
    if (!latestRatioRow) return false;
    return Object.entries(latestRatioRow).some(
      ([k, v]) => k.endsWith("_flag") && v === "MIXED_TAXONOMY",
    );
  }, [latestRatioRow]);

  const tt99BridgeActive = useMemo(() => {
    const periods = [
      ...(latestTaxonomyVersion ? [{ taxonomy_version: latestTaxonomyVersion }] : []),
      ...dupontSeries,
    ];
    return isTt99BridgeActive(
      periods,
      null,
      hasMixedRowFlag ? "MIXED_TAXONOMY" : statusFlag ?? null,
    );
  }, [dupontSeries, hasMixedRowFlag, latestTaxonomyVersion, statusFlag]);

  const negativeEquityFlag = useMemo(() => {
    const candidateFlags = [
      readRowString(latestRatioRow, "roe_total_flag"),
      readRowString(latestRatioRow, "roe_parent_flag"),
      readRowString(latestRatioRow, "debt_to_equity_flag"),
      readRowString(latestRatioRow, "net_debt_to_equity_flag"),
    ];
    return candidateFlags.find((f) => Boolean(formatNegativeEquityLabel(f))) ?? null;
  }, [latestRatioRow]);

  const pillarScores = useMemo(() => computePentagonPillarScores(items), [items]);
  const radarSeries = useMemo(
    () => [
      {
        id: ticker,
        label: ticker,
        values: pillarScores.map((p) => p.score),
      },
    ],
    [pillarScores, ticker],
  );
  const peerCohortCaption = useMemo(() => formatPeerCohortCaption(items), [items]);

  const filteredItems = useMemo(() => {
    if (activeGroup === "ALL") return items;
    const def = FILTER_GROUPS.find((g) => g.key === activeGroup);
    if (!def) return items;
    const catSet = new Set(def.categories);
    return items.filter((item) => catSet.has(item.category));
  }, [activeGroup, items]);

  return (
    <View testID="s08-ratios-panel" style={{ gap: spacing[3] }}>
      {!hideTt99Banner ? (
        <TT99WarningBanner testID="s10-tt99-warning-banner" visible={tt99BridgeActive} />
      ) : null}

      {negativeEquityFlag ? (
        <NegativeEquityNote flag={negativeEquityFlag} metricName="ROE / Đòn bẩy" />
      ) : null}

      {/* 5-Pillar Pentagon Radar */}
      <View
        testID="s10-radar-card"
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing.semantic.cardPadding,
            gap: spacing[2],
          },
        ]}
      >
        <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              fontWeight: "600",
              flex: 1,
            }}
          >
            Hồ sơ sức khỏe 5 trụ cột
          </Text>
          {peerCohortCaption ? (
            <Text
              maxFontSizeMultiplier={1.5}
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {peerCohortCaption}
            </Text>
          ) : null}
        </View>

        {isLoading && !data ? (
          <SkeletonShimmer height={210} />
        ) : (
          <PentagonRadarSvg testID="s10-pentagon-radar" series={radarSeries} />
        )}
      </View>

      {/* DuPont 5-Factor Decomposition */}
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

      {/* Peer Benchmark Ratios List with PeerBandSvg */}
      {isLoading && !data ? (
        <SkeletonShimmer height={180} />
      ) : isError && !data ? (
        <ErrorRetry
          message={errorMessage ?? "Không thể tải chỉ số ngành."}
          onRetry={onRetry}
        />
      ) : items.length === 0 ? (
        <EmptyState
          title="Chưa có dữ liệu tỷ số"
          description="Chưa có dữ liệu đối chiếu tỷ số ngành cho kỳ báo cáo đã chọn."
        />
      ) : (
        <View
          testID="s10-ratios-list-card"
          style={[
            styles.card,
            {
              backgroundColor: colors.surface.surface,
              borderColor: colors.border.default,
              borderRadius: radius.lg,
              padding: spacing.semantic.cardPadding,
              gap: spacing[2],
            },
          ]}
        >
          <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
            <Text
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.sectionTitle.fontSize,
                fontWeight: "600",
                flex: 1,
                minWidth: 160,
              }}
            >
              Đối chiếu tỷ số với dải ngành (P25–P75)
            </Text>
            {onChangeShowAllRatios ? (
              <View
                style={[
                  styles.modeToggleWrap,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.md,
                  },
                ]}
              >
                <Pressable
                  testID="s10-scope-core"
                  onPress={() => onChangeShowAllRatios(false)}
                  accessibilityRole="button"
                  accessibilityLabel="Hiển thị nhóm tỷ số cốt lõi"
                  accessibilityState={{ selected: !showAllRatios }}
                  style={[
                    styles.modeBtn,
                    {
                      backgroundColor: !showAllRatios
                        ? colors.brand.primary
                        : "transparent",
                      borderRadius: radius.sm,
                    },
                  ]}
                >
                  <Text
                    maxFontSizeMultiplier={1.4}
                    style={{
                      color: !showAllRatios
                        ? colors.brand.primaryForeground
                        : colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "600",
                    }}
                  >
                    Cốt lõi
                  </Text>
                </Pressable>
                <Pressable
                  testID="s10-scope-all"
                  onPress={() => onChangeShowAllRatios(true)}
                  accessibilityRole="button"
                  accessibilityLabel="Hiển thị tất cả tỷ số"
                  accessibilityState={{ selected: showAllRatios }}
                  style={[
                    styles.modeBtn,
                    {
                      backgroundColor: showAllRatios
                        ? colors.brand.primary
                        : "transparent",
                      borderRadius: radius.sm,
                    },
                  ]}
                >
                  <Text
                    maxFontSizeMultiplier={1.4}
                    style={{
                      color: showAllRatios
                        ? colors.brand.primaryForeground
                        : colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "600",
                    }}
                  >
                    Tất cả
                  </Text>
                </Pressable>
              </View>
            ) : null}
          </View>

          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={{ gap: spacing["1_5"] }}
          >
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
                      backgroundColor: selected
                        ? colors.brand.accentSoft
                        : colors.surface.surfaceMuted,
                      borderColor: selected
                        ? colors.brand.accentInk
                        : colors.border.default,
                      borderRadius: radius.pill,
                      paddingHorizontal: spacing["2_5"],
                      paddingVertical: 5,
                    },
                  ]}
                >
                  <Text
                    maxFontSizeMultiplier={1.5}
                    style={{
                      color: selected ? colors.brand.accentInk : colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "600",
                    }}
                  >
                    {group.label}
                  </Text>
                </Pressable>
              );
            })}
          </ScrollView>

          {filteredItems.length === 0 ? (
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
              }}
            >
              Chưa có tỷ số thuộc nhóm lọc này.
            </Text>
          ) : (
            filteredItems.map((item) => {
              const rawFlag = readRowString(
                latestRatioRow,
                `${item.metric_name}_flag`,
              );
              const negEquity = formatNegativeEquityLabel(rawFlag);
              const formatted =
                negEquity ??
                formatRatioByTypeVi(item.company_value, item.format_type);
              const canInspect = isCatalogRatioName(item.metric_name);
              const flagMeta =
                rawFlag && rawFlag !== "VALID"
                  ? getRatioStatusFlagMetaVi(rawFlag)
                  : null;
              const labelVi = sanitizeTextVi(
                item.display_name_vn,
                getCatalogRatioLabelVi(item.metric_name),
              );

              return (
                <Pressable
                  key={item.metric_name}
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
                  style={({ pressed }) => [
                    styles.ratioRowCard,
                    {
                      backgroundColor: pressed
                        ? colors.surface.surfaceHover
                        : colors.surface.surfaceMuted,
                      borderColor: colors.border.default,
                      borderRadius: radius.md,
                      padding: spacing["2_5"],
                      gap: spacing["1_5"],
                    },
                  ]}
                >
                  <View style={[styles.ratioTopRow, { gap: spacing[2] }]}>
                    <View style={styles.flexOne}>
                      <Text
                        style={{
                          color: colors.ink.primary,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.bodyCompact.fontSize,
                          fontWeight: "600",
                        }}
                      >
                        {labelVi}
                      </Text>
                    </View>
                    <Text
                      selectable
                      style={[
                        TABULAR_NUMS_STYLE,
                        {
                          color: colors.ink.primary,
                          fontFamily: typography.fontFamily.monoPrimary,
                          fontSize: typography.scale.monoCell.fontSize,
                          fontWeight: "700",
                        },
                      ]}
                    >
                      {formatted}
                    </Text>
                    <ChevronRightIcon size={15} color={colors.ink.subtle} />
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
                  />

                  <View style={[styles.ratioMetaRow, { gap: spacing[2] }]}>
                    <Text
                      maxFontSizeMultiplier={1.5}
                      style={[
                        TABULAR_NUMS_STYLE,
                        {
                          color: colors.ink.muted,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.caption.fontSize,
                        },
                      ]}
                    >
                      {`P25 ${formatRatioByTypeVi(item.peer_p25, item.format_type)} · TV ${formatRatioByTypeVi(item.peer_median, item.format_type)} · P75 ${formatRatioByTypeVi(item.peer_p75, item.format_type)}`}
                    </Text>
                    <View style={[styles.ratioMetaBadges, { gap: spacing["1_5"] }]}>
                      {typeof item.percentile_rank === "number" &&
                      Number.isFinite(item.percentile_rank) ? (
                        <Text
                          maxFontSizeMultiplier={1.5}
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
                          {`PV ${formatIntegerVi(item.percentile_rank)}`}
                        </Text>
                      ) : null}
                      {flagMeta ? (
                        <Text
                          maxFontSizeMultiplier={1.4}
                          style={{
                            color:
                              flagMeta.tone === "high"
                                ? colors.risk.high
                                : flagMeta.tone === "mid"
                                  ? colors.risk.mid
                                  : colors.ink.muted,
                            fontFamily: typography.fontFamily.sansPrimary,
                            fontSize: typography.scale.caption.fontSize,
                            fontWeight: "600",
                          }}
                        >
                          {flagMeta.label}
                        </Text>
                      ) : null}
                    </View>
                  </View>
                </Pressable>
              );
            })
          )}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  sectionHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
  },
  chip: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  modeToggleWrap: {
    flexDirection: "row",
    borderWidth: 1,
    padding: 2,
    gap: 2,
    borderCurve: "continuous",
  },
  modeBtn: {
    paddingHorizontal: 8,
    paddingVertical: 4,
  },
  ratioRowCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  ratioTopRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  ratioMetaRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
  },
  ratioMetaBadges: {
    flexDirection: "row",
    alignItems: "center",
  },
});
