import React, { useMemo } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type {
  CompanyProfileResponse,
  MLScoreItem,
  RedFlagItem,
  SourceDrawerRequest,
} from "@/api/queries/company";
import {
  PIOTROSKI_CRITERIA_META_VI,
  formatPiotroskiNaReasonVi,
  getBeneishFlagMetaVi,
  getCatalogRatioLabelVi,
  getRatioStatusFlagMetaVi,
  type CatalogRatioName,
} from "@/compliance/ratio-lineage-catalog";
import { ChevronRightIcon, FileCheckIcon } from "@/components";
import { RedFlagAccordionRow } from "@/components/red-flag-accordion-row";
import type { PeriodType } from "@/context/global-context";
import { deduplicateRedFlags } from "../company-dossier-utils";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentVi,
  formatPeriodLabelVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";

type CoreEarningsPoint = CompanyProfileResponse["core_earnings_series"][number];

export interface QualityTabProps {
  readonly ticker: string;
  readonly periodType: PeriodType;
  readonly periodEndDate?: string | null;
  readonly coreEarningsSeries?: readonly CoreEarningsPoint[];
  readonly latestRatioRow: Record<string, unknown> | null;
  readonly latestMl: MLScoreItem | null;
  readonly activeRedFlags: readonly RedFlagItem[];
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
  readonly onOpenModelSource: (
    title: string,
    primaryLabel: string,
    primaryValue: string,
    ml: MLScoreItem,
  ) => void;
  readonly onOpenRedFlagSource: (flag: RedFlagItem) => void;
}

interface BeneishComponentDef {
  readonly code: string;
  readonly labelVi: string;
  readonly proxyRatioName?: CatalogRatioName;
  readonly proxyLabelVi?: string;
  readonly formatType?: "PERCENT" | "DAYS" | "MULTIPLE";
}

const BENEISH_COMPONENTS: readonly BeneishComponentDef[] = [
  {
    code: "DSRI",
    labelVi: "Chỉ số phải thu / Doanh thu",
    proxyRatioName: "dso",
    proxyLabelVi: "DSO",
    formatType: "DAYS",
  },
  {
    code: "GMI",
    labelVi: "Chỉ số suy giảm biên gộp",
    proxyRatioName: "gross_margin",
    proxyLabelVi: "Biên gộp",
    formatType: "PERCENT",
  },
  { code: "AQI", labelVi: "Chỉ số chất lượng tài sản dài hạn" },
  {
    code: "SGI",
    labelVi: "Chỉ số tăng trưởng doanh thu",
    proxyRatioName: "revenue_growth_yoy",
    proxyLabelVi: "Tăng trưởng DT",
    formatType: "PERCENT",
  },
  { code: "DEPI", labelVi: "Chỉ số tỷ lệ khấu hao TSCĐ" },
  { code: "SGAI", labelVi: "Chỉ số chi phí bán hàng & QLDN" },
  {
    code: "LVGI",
    labelVi: "Chỉ số đòn bẩy nợ phải trả",
    proxyRatioName: "liabilities_to_assets",
    proxyLabelVi: "Nợ / TS",
    formatType: "PERCENT",
  },
  {
    code: "TATA",
    labelVi: "Dồn tích kế toán / Tổng tài sản",
    proxyRatioName: "accruals_to_assets",
    proxyLabelVi: "Dồn tích / TS",
    formatType: "PERCENT",
  },
];

function readRowNumber(
  row: Record<string, unknown> | null,
  field: string,
): number | null {
  if (!row) return null;
  const val = row[field];
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

export function QualityTab({
  ticker,
  periodType,
  periodEndDate,
  coreEarningsSeries = [],
  latestRatioRow,
  latestMl,
  activeRedFlags,
  onOpenSource,
  onOpenModelSource,
  onOpenRedFlagSource,
}: QualityTabProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  const sortedCore = useMemo(
    () =>
      [...coreEarningsSeries].sort((a, b) =>
        b.period_end_date.localeCompare(a.period_end_date),
      ),
    [coreEarningsSeries],
  );
  const activeCore = useMemo(() => {
    if (sortedCore.length === 0) return null;
    if (periodEndDate) {
      const exact = sortedCore.find((c) => c.period_end_date === periodEndDate);
      if (exact) return exact;
    }
    return sortedCore[0] ?? null;
  }, [periodEndDate, sortedCore]);

  const activeCoreDate = activeCore?.period_end_date ?? periodEndDate ?? undefined;
  const latestRatioDate =
    typeof latestRatioRow?.period_end_date === "string" &&
    latestRatioRow.period_end_date.trim().length > 0
      ? latestRatioRow.period_end_date
      : activeCoreDate;

  const accrualsVal = readRowNumber(latestRatioRow, "accruals_to_assets");
  const ocfToNiVal = readRowNumber(latestRatioRow, "ocf_to_net_income");

  const coreMetrics = useMemo<
    readonly {
      readonly ratioName: CatalogRatioName;
      readonly label: string;
      readonly formatted: string;
      readonly formatType: "PERCENT" | "MULTIPLE";
      readonly periodEndDate?: string;
      readonly flag?: string | null;
    }[]
  >(
    () => [
      {
        ratioName: "core_operating_margin",
        label: "Biên LN cốt lõi",
        formatted: formatPercentVi(activeCore?.core_operating_margin, { decimals: 1 }),
        formatType: "PERCENT",
        periodEndDate: activeCoreDate,
        flag: activeCore?.core_operating_margin_flag,
      },
      {
        ratioName: "core_to_ebt_ratio",
        label: "LN lõi / EBT",
        formatted: formatPercentVi(activeCore?.core_to_ebt_ratio, { decimals: 1 }),
        formatType: "PERCENT",
        periodEndDate: activeCoreDate,
        flag: activeCore?.core_to_ebt_ratio_flag,
      },
      {
        ratioName: "non_core_distortion_to_assets",
        label: "Biến dạng phi lõi / TS",
        formatted: formatPercentVi(activeCore?.non_core_distortion_to_assets, {
          decimals: 1,
        }),
        formatType: "PERCENT",
        periodEndDate: activeCoreDate,
        flag: activeCore?.non_core_distortion_to_assets_flag,
      },
      {
        ratioName: "accruals_to_assets",
        label: "Dồn tích / Tổng TS",
        formatted: formatPercentVi(accrualsVal, { decimals: 1 }),
        formatType: "PERCENT",
        periodEndDate: latestRatioDate,
      },
      {
        ratioName: "ocf_to_net_income",
        label: "CFO / LNST",
        formatted: formatMultipleVi(ocfToNiVal, 2),
        formatType: "MULTIPLE",
        periodEndDate: latestRatioDate,
      },
    ],
    [accrualsVal, activeCore, activeCoreDate, latestRatioDate, ocfToNiVal],
  );

  const beneishMeta = useMemo(
    () => getBeneishFlagMetaVi(latestMl?.beneish_flag),
    [latestMl?.beneish_flag],
  );
  const beneishBadgeColors = useMemo(() => {
    if (beneishMeta.tone === "high") {
      return { bg: colors.risk.highSoft, fg: colors.risk.high };
    }
    if (beneishMeta.tone === "mid") {
      return { bg: colors.risk.midSoft, fg: colors.risk.mid };
    }
    if (beneishMeta.tone === "low") {
      return { bg: colors.risk.lowSoft, fg: colors.risk.low };
    }
    return { bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
  }, [beneishMeta.tone, colors]);

  const missingPiotroskiSet = useMemo(
    () => new Set<string>(latestMl?.piotroski_missing_criteria ?? []),
    [latestMl?.piotroski_missing_criteria],
  );
  const piotroskiNaReason = useMemo(
    () => formatPiotroskiNaReasonVi(latestMl?.piotroski_na_reason),
    [latestMl?.piotroski_na_reason],
  );
  const dedupedRedFlags = useMemo(
    () => deduplicateRedFlags(activeRedFlags),
    [activeRedFlags],
  );

  const openRatio = (
    ratioName: CatalogRatioName,
    displayValue: string,
    formatType: "PERCENT" | "MULTIPLE" | "DAYS",
    metricPeriodEndDate?: string,
  ) => {
    onOpenSource({
      kind: "ratio",
      ratioName,
      ticker,
      periodEndDate: metricPeriodEndDate,
      labelVi: getCatalogRatioLabelVi(ratioName),
      displayValue,
      formatType,
    });
  };

  return (
    <View testID="s08-quality-panel" style={{ gap: spacing[3] }}>
      {/* Core vs Non-Core Earnings */}
      <View
        testID="s11-core-earnings-card"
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
            Chất lượng lợi nhuận cốt lõi &amp; Dòng tiền
          </Text>
          {activeCore ? (
            <Text
              maxFontSizeMultiplier={1.5}
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              {formatPeriodLabelVi(activeCore.period_end_date, periodType)}
            </Text>
          ) : null}
        </View>

        {activeCore ? (
          <View
            style={[
              styles.headlineBox,
              {
                backgroundColor: colors.surface.surfaceMuted,
                borderColor: colors.border.default,
                borderRadius: radius.md,
                padding: spacing["2_5"],
              },
            ]}
          >
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              Lợi nhuận hoạt động cốt lõi (TTM)
            </Text>
            <Text
              selectable
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.screenTitle.fontSize,
                  fontWeight: "700",
                },
              ]}
            >
              {formatVndBillionsVi(activeCore.core_operating_profit_ttm, {
                accountingNegative: true,
                withUnit: true,
              })}
            </Text>
          </View>
        ) : null}

        <View style={[styles.metricsGrid, { gap: spacing[2] }]}>
          {coreMetrics.map((metric) => {
            const flagMeta =
              metric.flag && metric.flag !== "VALID"
                ? getRatioStatusFlagMetaVi(metric.flag)
                : null;
            return (
              <Pressable
                key={metric.ratioName}
                testID={`s11-core-metric-${metric.ratioName}`}
                onPress={() =>
                  openRatio(
                    metric.ratioName,
                    metric.formatted,
                    metric.formatType,
                    metric.periodEndDate,
                  )
                }
                accessibilityRole="button"
                accessibilityLabel={`Xem nguồn chỉ số ${metric.label}: ${metric.formatted}`}
                style={({ pressed }) => [
                  styles.metricTile,
                  {
                    backgroundColor: pressed
                      ? colors.surface.surfaceHover
                      : colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.md,
                    padding: spacing[2],
                  },
                ]}
              >
                <View style={styles.tileTopRow}>
                  <Text
                    maxFontSizeMultiplier={1.5}
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      flex: 1,
                    }}
                  >
                    {metric.label}
                  </Text>
                  <ChevronRightIcon size={13} color={colors.ink.subtle} />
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
                  {metric.formatted}
                </Text>
                {flagMeta ? (
                  <Text
                    maxFontSizeMultiplier={1.4}
                    style={{
                      color: colors.risk.mid,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                    }}
                  >
                    {flagMeta.label}
                  </Text>
                ) : null}
              </Pressable>
            );
          })}
        </View>

        {sortedCore.length > 1 ? (
          <View style={{ gap: spacing["1_5"], paddingTop: spacing[1] }}>
            <Text
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              Chuỗi kỳ gần đây
            </Text>
            {sortedCore.slice(0, 4).map((ce) => (
              <View
                key={ce.period_end_date}
                style={[
                  styles.historyRow,
                  { borderBottomColor: colors.border.default, paddingVertical: 4 },
                ]}
              >
                <Text
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "600",
                    minWidth: 56,
                  }}
                >
                  {formatPeriodLabelVi(ce.period_end_date, periodType)}
                </Text>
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
                  {`Biên lõi ${formatPercentVi(ce.core_operating_margin, { decimals: 1 })} · Lõi/EBT ${formatPercentVi(ce.core_to_ebt_ratio, { decimals: 1 })}`}
                </Text>
              </View>
            ))}
          </View>
        ) : null}
      </View>

      {/* Beneish M-8 Components & Alert Signal */}
      <View
        testID="s11-beneish-card"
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
            Beneish M-Score (8 nhân tố)
          </Text>
          <View
            style={[
              styles.statusBadge,
              {
                backgroundColor: beneishBadgeColors.bg,
                borderRadius: radius.sm,
                paddingHorizontal: spacing[2],
                paddingVertical: 3,
              },
            ]}
          >
            <Text
              maxFontSizeMultiplier={1.5}
              style={{
                color: beneishBadgeColors.fg,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "700",
              }}
            >
              {beneishMeta.label}
            </Text>
          </View>
        </View>

        <View style={[styles.scoreSummaryRow, { gap: spacing[3] }]}>
          <Text
            selectable
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.displayKpi.fontSize,
                fontWeight: "700",
              },
            ]}
          >
            {formatNumberVi(latestMl?.beneish_m8_score, 2)}
          </Text>
          <View style={styles.flexOne}>
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {beneishMeta.description}
            </Text>
          </View>
        </View>

        <View style={{ gap: spacing["1_5"] }}>
          {BENEISH_COMPONENTS.map((comp) => {
            const proxyVal = comp.proxyRatioName
              ? readRowNumber(latestRatioRow, comp.proxyRatioName)
              : null;
            const proxyFormatted =
              proxyVal !== null
                ? comp.formatType === "DAYS"
                  ? `${formatIntegerVi(proxyVal)} ngày`
                  : formatPercentVi(proxyVal, { decimals: 1 })
                : "Theo mô hình M-8";
            return (
              <View
                key={comp.code}
                style={[
                  styles.componentRow,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.sm,
                    paddingHorizontal: spacing[2],
                    paddingVertical: spacing["1_5"],
                    gap: spacing[2],
                  },
                ]}
              >
                <Text
                  maxFontSizeMultiplier={1.5}
                  style={{
                    color: colors.brand.accentInk,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "700",
                    minWidth: 42,
                  }}
                >
                  {comp.code}
                </Text>
                <Text
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    flex: 1,
                    minWidth: 0,
                  }}
                >
                  {comp.labelVi}
                </Text>
                <Text
                  maxFontSizeMultiplier={1.5}
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: proxyVal !== null ? colors.ink.primary : colors.ink.subtle,
                      fontFamily:
                        proxyVal !== null
                          ? typography.fontFamily.monoPrimary
                          : typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: proxyVal !== null ? "600" : "400",
                    },
                  ]}
                >
                  {comp.proxyLabelVi && proxyVal !== null
                    ? `${comp.proxyLabelVi}: ${proxyFormatted}`
                    : proxyFormatted}
                </Text>
              </View>
            );
          })}
        </View>

        {latestMl ? (
          <Pressable
            testID="s11-beneish-source-btn"
            onPress={() =>
              onOpenModelSource(
                "Điểm số Beneish M-Score",
                "Chỉ báo khả năng điều chỉnh lợi nhuận (M-8)",
                formatNumberVi(latestMl.beneish_m8_score, 2),
                latestMl,
              )
            }
            accessibilityRole="button"
            hitSlop={{ top: 4, bottom: 4 }}
            accessibilityLabel="Kiểm chứng nguồn mô hình Beneish M-Score"
            style={({ pressed }) => [
              styles.sourceBtn,
              {
                backgroundColor: pressed
                  ? colors.surface.surfaceHover
                  : colors.brand.accentSoft,
                borderRadius: radius.sm,
                paddingHorizontal: spacing["2_5"],
                paddingVertical: spacing["1_5"],
                gap: spacing["1_5"],
              },
            ]}
          >
            <FileCheckIcon size={14} color={colors.brand.accentInk} />
            <Text
              maxFontSizeMultiplier={1.6}
              style={{
                color: colors.brand.accentInk,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              Kiểm chứng nguồn mô hình
            </Text>
          </Pressable>
        ) : null}
      </View>

      {/* Piotroski F-9 Checklist */}
      <View
        testID="s11-piotroski-card"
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
            Bảng kiểm Piotroski F-Score (9 tiêu chí)
          </Text>
          <Text
            selectable
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.brand.accentInk,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.sectionTitle.fontSize,
                fontWeight: "700",
              },
            ]}
          >
            {latestMl?.piotroski_f_score !== null &&
            latestMl?.piotroski_f_score !== undefined
              ? `${formatIntegerVi(latestMl.piotroski_f_score)}/9`
              : "N/A"}
          </Text>
        </View>

        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
          }}
        >
          {piotroskiNaReason
            ? `${piotroskiNaReason} (${formatIntegerVi(latestMl?.piotroski_valid_components_count ?? 0)}/9 tiêu chí khả dụng)`
            : `Độ phủ dữ liệu: ${formatIntegerVi(latestMl?.piotroski_valid_components_count ?? 0)}/9 tiêu chí đầu vào hợp lệ.`}
        </Text>

        <View style={{ gap: spacing["1_5"] }}>
          {PIOTROSKI_CRITERIA_META_VI.map((criterion, idx) => {
            const isMissing = missingPiotroskiSet.has(criterion.code);
            const statusText = !latestMl
              ? "Chưa có dữ liệu"
              : isMissing
                ? "Thiếu dữ liệu"
                : "Đủ đầu vào";
            const statusColor = !latestMl
              ? colors.ink.subtle
              : isMissing
                ? colors.risk.mid
                : colors.risk.low;
            return (
              <View
                key={criterion.code}
                testID={`s11-piotroski-row-${criterion.code}`}
                style={[
                  styles.componentRow,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.sm,
                    paddingHorizontal: spacing[2],
                    paddingVertical: spacing["1_5"],
                    gap: spacing[2],
                  },
                ]}
              >
                <Text
                  maxFontSizeMultiplier={1.5}
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.ink.subtle,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "700",
                      minWidth: 22,
                    },
                  ]}
                >
                  {`F${idx + 1}`}
                </Text>
                <Text
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    flex: 1,
                    minWidth: 0,
                  }}
                >
                  {criterion.labelVi}
                </Text>
                <Text
                  maxFontSizeMultiplier={1.5}
                  style={{
                    color: statusColor,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "600",
                  }}
                >
                  {statusText}
                </Text>
              </View>
            );
          })}
        </View>

        {latestMl ? (
          <Pressable
            testID="s11-piotroski-source-btn"
            onPress={() =>
              onOpenModelSource(
                "Điểm số Piotroski F-Score",
                "Tổng điểm 9 tiêu chí cơ bản",
                latestMl.piotroski_f_score !== null &&
                  latestMl.piotroski_f_score !== undefined
                  ? `${formatIntegerVi(latestMl.piotroski_f_score)}/9`
                  : "N/A",
                latestMl,
              )
            }
            accessibilityRole="button"
            hitSlop={{ top: 4, bottom: 4 }}
            accessibilityLabel="Kiểm chứng nguồn mô hình Piotroski F-Score"
            style={({ pressed }) => [
              styles.sourceBtn,
              {
                backgroundColor: pressed
                  ? colors.surface.surfaceHover
                  : colors.brand.accentSoft,
                borderRadius: radius.sm,
                paddingHorizontal: spacing["2_5"],
                paddingVertical: spacing["1_5"],
                gap: spacing["1_5"],
              },
            ]}
          >
            <FileCheckIcon size={14} color={colors.brand.accentInk} />
            <Text
              maxFontSizeMultiplier={1.6}
              style={{
                color: colors.brand.accentInk,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              Kiểm chứng nguồn F-Score
            </Text>
          </Pressable>
        ) : null}
      </View>

      {/* Accounting Red Flags Accordion List */}
      <View
        testID="s11-red-flags-card"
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
            Danh sách cờ đỏ kế toán
          </Text>
          <View
            style={[
              styles.statusBadge,
              {
                backgroundColor:
                  dedupedRedFlags.length > 0
                    ? colors.risk.highSoft
                    : colors.risk.lowSoft,
                borderRadius: radius.sm,
                paddingHorizontal: spacing[2],
                paddingVertical: 2,
              },
            ]}
          >
            <Text
              maxFontSizeMultiplier={1.5}
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color:
                    dedupedRedFlags.length > 0 ? colors.risk.high : colors.risk.low,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "700",
                },
              ]}
            >
              {`${formatIntegerVi(dedupedRedFlags.length)} cờ đỏ`}
            </Text>
          </View>
        </View>

        {dedupedRedFlags.length === 0 ? (
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
            }}
          >
            Không ghi nhận cờ đỏ kế toán nào trong kỳ đã chọn.
          </Text>
        ) : (
          dedupedRedFlags.map((flag, idx) => (
            <RedFlagAccordionRow
              key={`${flag.flag_code}-${idx}`}
              testID={`s08-quality-flag-${idx}`}
              flag={flag}
              onInspectSource={onOpenRedFlagSource}
            />
          ))
        )}
      </View>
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
  headlineBox: {
    borderWidth: 1,
    borderCurve: "continuous",
    gap: 2,
  },
  metricsGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  metricTile: {
    flexGrow: 1,
    flexBasis: "46%",
    minWidth: 132,
    borderWidth: 1,
    borderCurve: "continuous",
    gap: 3,
  },
  tileTopRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 4,
  },
  historyRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
    borderBottomWidth: StyleSheet.hairlineWidth,
    gap: 6,
  },
  statusBadge: {
    borderCurve: "continuous",
  },
  scoreSummaryRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
  },
  componentRow: {
    flexDirection: "row",
    alignItems: "center",
    borderWidth: 1,
    borderCurve: "continuous",
  },
  sourceBtn: {
    flexDirection: "row",
    alignItems: "center",
    alignSelf: "flex-start",
    minHeight: 36,
    borderCurve: "continuous",
  },
});
