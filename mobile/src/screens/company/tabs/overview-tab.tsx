import React, { useMemo } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type {
  CompanyBondSignalsResponse,
  MLScoreItem,
  RedFlagItem,
  SourceDrawerRequest,
} from "@/api/queries/company";
import {
  NEGATIVE_EQUITY_FLAG,
  formatNegativeEquityLabel,
  sanitizeTextVi,
} from "@/compliance/legal";
import {
  ALTMAN_ZONE_LABELS_VI,
  formatRedFlagCodeLabelVi,
  getCatalogRatioLabelVi,
  getRatioStatusFlagMetaVi,
} from "@/compliance/ratio-lineage-catalog";
import {
  Button,
  ChevronRightIcon,
  ErrorRetry,
  FileCheckIcon,
  KpiMetricTile,
  NegativeEquityNote,
  RiskTierBadge,
  SkeletonShimmer,
} from "@/components";
import { BondWallSvg } from "@/components/charts/bond-wall-svg";
import { SparklineSvg, type SparklinePoint } from "@/components/charts/sparkline-svg";
import { deduplicateRedFlags } from "../company-dossier-utils";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatNumberVi,
  formatPercentVi,
} from "@/utils/format-vn";

export interface OverviewTabProps {
  readonly ticker: string;
  readonly periodLabel: string;
  readonly mlScores: readonly MLScoreItem[];
  readonly latestMl: MLScoreItem | null;
  readonly latestRatioRow: Record<string, unknown> | null;
  readonly activeRedFlags: readonly RedFlagItem[];
  readonly bondSignals?: CompanyBondSignalsResponse;
  readonly bondSignalsLoading?: boolean;
  readonly bondSignalsError?: boolean;
  readonly bondSignalsErrorMessage?: string;
  readonly onRetryBondSignals?: () => void;
  readonly onSelectQualityTab: () => void;
  readonly onOpenTearSheet: () => void;
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
  readonly onOpenModelSource: (
    title: string,
    primaryLabel: string,
    primaryValue: string,
    ml: MLScoreItem,
  ) => void;
  readonly onOpenRedFlagSource: (flag: RedFlagItem) => void;
}

export function OverviewTab({
  ticker,
  periodLabel,
  mlScores,
  latestMl,
  latestRatioRow,
  activeRedFlags,
  bondSignals,
  bondSignalsLoading = false,
  bondSignalsError = false,
  bondSignalsErrorMessage,
  onRetryBondSignals,
  onSelectQualityTab,
  onOpenTearSheet,
  onOpenSource,
  onOpenModelSource,
  onOpenRedFlagSource,
}: OverviewTabProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  const pdVal = latestMl?.calibrated_distress_prob;
  const pdFormatted = formatPercentVi(pdVal, { decimals: 1 });
  const zVal = latestMl?.altman_z_double_prime;
  const mVal = latestMl?.beneish_m8_score;
  const fVal = latestMl?.piotroski_f_score;

  const pdSparklinePoints = useMemo<readonly SparklinePoint[]>(() => {
    if (!mlScores || mlScores.length === 0) return [];
    const chronological = [...mlScores].sort((a, b) =>
      a.period_end_date.localeCompare(b.period_end_date),
    );
    return chronological.map((item) => ({
      label: item.period_end_date,
      value: item.calibrated_distress_prob,
    }));
  }, [mlScores]);

  const sparklineTone = useMemo(() => {
    const tier = latestMl?.risk_tier;
    if (tier === "R4" || tier === "R5") return "high" as const;
    if (tier === "R3") return "mid" as const;
    if (tier === "R1" || tier === "R2") return "low" as const;
    return "brand" as const;
  }, [latestMl?.risk_tier]);

  const roeTotalRaw =
    typeof latestRatioRow?.roe_total === "number" ? latestRatioRow.roe_total : null;
  const roeTotalFlag =
    typeof latestRatioRow?.roe_total_flag === "string"
      ? latestRatioRow.roe_total_flag
      : null;
  const roePeriodEndDate =
    typeof latestRatioRow?.period_end_date === "string"
      ? latestRatioRow.period_end_date
      : undefined;
  const roeNegLabel = formatNegativeEquityLabel(roeTotalFlag);
  const hasRoe = roeTotalRaw !== null || roeNegLabel !== null;
  const roeDisplay = roeNegLabel ?? formatPercentVi(roeTotalRaw, { decimals: 1 });

  const beneishSubtitle = useMemo(() => {
    if (!latestMl) return "Chưa có dữ liệu";
    if (latestMl.beneish_flag && latestMl.beneish_flag !== "VALID") {
      return getRatioStatusFlagMetaVi(latestMl.beneish_flag).label;
    }
    return "Chỉ báo chất lượng BCTC · Chạm xem nguồn";
  }, [latestMl]);

  const fScoreDisplay =
    fVal !== null && fVal !== undefined ? `${formatIntegerVi(fVal)}/9` : "—";
  const dedupedRedFlags = useMemo(
    () => deduplicateRedFlags(activeRedFlags),
    [activeRedFlags],
  );

  return (
    <View testID="s08-overview-panel" style={{ gap: spacing[3] }}>
      {/* Hero 1Y PD Card with Sparkline */}
      <Pressable
        testID="s08-kpi-1ypd"
        disabled={!latestMl}
        onPress={() => {
          if (latestMl) {
            onOpenModelSource(
              "Xác suất kiệt quệ 1 năm (1Y PD)",
              "Xác suất hiệu chỉnh 12 tháng",
              pdFormatted,
              latestMl,
            );
          }
        }}
        accessibilityRole={latestMl ? "button" : "text"}
        accessibilityLabel={`Xác suất kiệt quệ 1 năm: ${pdFormatted}${latestMl?.risk_tier ? `, nhóm ${latestMl.risk_tier}` : ""}`}
        style={({ pressed }) => [
          styles.heroCard,
          {
            backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing.semantic.cardPaddingRelaxed,
            gap: spacing[2],
          },
        ]}
      >
        <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
          <View style={styles.flexOne}>
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                fontWeight: "600",
              }}
            >
              Xác suất kiệt quệ 1 năm (1Y PD)
            </Text>
          </View>
          {latestMl ? (
            <View style={[styles.sourceTag, { gap: 4 }]}>
              <FileCheckIcon size={14} color={colors.brand.accentInk} />
              <Text
                style={{
                  color: colors.brand.accentInk,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                }}
              >
                Nguồn mô hình
              </Text>
            </View>
          ) : null}
        </View>

        <View style={[styles.heroMetricRow, { gap: spacing[3] }]}>
          <View style={styles.heroLeftCol}>
            <Text
              selectable={!latestMl}
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.displayKpi.fontSize,
                  lineHeight: typography.scale.displayKpi.lineHeight,
                  fontWeight: "700",
                },
              ]}
            >
              {pdFormatted}
            </Text>
            <View style={[styles.heroBadgesRow, { gap: spacing[2] }]}>
              <RiskTierBadge tier={latestMl?.risk_tier ?? null} compact />
              {latestMl?.risk_market_percentile !== null &&
              latestMl?.risk_market_percentile !== undefined ? (
                <Text
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                    },
                  ]}
                >
                  {`Phân vị ${formatPercentVi(latestMl.risk_market_percentile, { alreadyPercent: true, decimals: 0 })}`}
                </Text>
              ) : null}
            </View>
          </View>

          <View style={styles.sparklineBox}>
            <SparklineSvg
              testID="s08-pd-sparkline"
              points={pdSparklinePoints}
              height={46}
              tone={sparklineTone}
              accessibilityLabel={`Xu hướng xác suất kiệt quệ 1 năm của ${ticker}: hiện tại ${pdFormatted}`}
              emptyLabel="Chưa đủ dữ liệu kỳ"
            />
          </View>
        </View>
      </Pressable>

      {/* Classical Model Trio + ROE Total Grid */}
      <View style={{ gap: spacing[2] }}>
        <View style={[styles.kpiRow, { gap: spacing[2] }]}>
          <KpiMetricTile
            testID="s08-kpi-altman"
            label="Altman Z″"
            value={formatNumberVi(zVal, 2)}
            subtitle={
              latestMl?.altman_zone
                ? (ALTMAN_ZONE_LABELS_VI[latestMl.altman_zone] ?? "Chạm xem nguồn")
                : "Chưa có dữ liệu"
            }
            onPress={
              latestMl
                ? () =>
                    onOpenModelSource(
                      "Điểm số Altman Z″",
                      "Chỉ số Z″ thị trường mới nổi",
                      formatNumberVi(zVal, 2),
                      latestMl,
                    )
                : undefined
            }
            style={styles.flexOne}
          />
          <KpiMetricTile
            testID="s08-kpi-beneish"
            label="Beneish M-Score"
            value={formatNumberVi(mVal, 2)}
            subtitle={beneishSubtitle}
            onPress={
              latestMl
                ? () =>
                    onOpenModelSource(
                      "Điểm số Beneish M-Score",
                      "Chỉ báo khả năng điều chỉnh lợi nhuận",
                      formatNumberVi(mVal, 2),
                      latestMl,
                    )
                : undefined
            }
            style={styles.flexOne}
          />
        </View>

        <View style={[styles.kpiRow, { gap: spacing[2] }]}>
          <KpiMetricTile
            testID="s08-kpi-fscore"
            label="Piotroski F-Score"
            value={fScoreDisplay}
            subtitle="Sức khỏe tài chính 9 tiêu chí"
            onPress={
              latestMl
                ? () =>
                    onOpenModelSource(
                      "Điểm số Piotroski F-Score",
                      "Tổng điểm 9 tiêu chí cơ bản",
                      fScoreDisplay,
                      latestMl,
                    )
                : undefined
            }
            style={styles.flexOne}
          />
          <KpiMetricTile
            testID="s08-kpi-roe-total"
            label="ROE Tổng"
            value={roeDisplay}
            subtitle={hasRoe ? "Chạm xem công thức" : "Chưa có dữ liệu"}
            onPress={
              hasRoe
                ? () =>
                    onOpenSource({
                      kind: "ratio",
                      ratioName: "roe_total",
                      ticker,
                      periodEndDate: roePeriodEndDate,
                      labelVi: getCatalogRatioLabelVi("roe_total"),
                      displayValue: roeDisplay,
                      formatType: "PERCENT",
                    })
                : undefined
            }
            style={styles.flexOne}
          />
        </View>
      </View>

      {roeTotalFlag === NEGATIVE_EQUITY_FLAG ? (
        <NegativeEquityNote flag={roeTotalFlag} metricName="ROE Tổng" />
      ) : null}

      {/* Bond Maturity Wall */}
      {bondSignalsLoading && !bondSignals ? (
        <SkeletonShimmer height={176} testID="s08-bond-wall-skeleton" />
      ) : bondSignalsError && !bondSignals ? (
        <ErrorRetry
          testID="s08-bond-wall-error"
          title="Không thể tải tín hiệu trái phiếu"
          message={bondSignalsErrorMessage ?? "Vui lòng thử lại."}
          onRetry={onRetryBondSignals}
        />
      ) : (
        <BondWallSvg testID="s08-bond-wall" bondSignals={bondSignals} />
      )}

      {/* Accounting Red Flags Summary */}
      <View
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
        <View style={styles.sectionHeaderRow}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              fontWeight: "600",
              flex: 1,
            }}
          >
            {`Cờ đỏ kế toán kỳ ${periodLabel}`}
          </Text>
          <Button
            title="Xem mục Chất lượng"
            variant="ghost"
            size="sm"
            onPress={onSelectQualityTab}
          />
        </View>

        {dedupedRedFlags.length === 0 ? (
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
            }}
          >
            Chưa ghi nhận cảnh báo cờ đỏ trong kỳ đang chọn.
          </Text>
        ) : (
          dedupedRedFlags.slice(0, 3).map((flag, idx) => (
            <Pressable
              key={`${flag.flag_code}-${idx}`}
              testID={`s08-red-flag-item-${idx}`}
              onPress={() => onOpenRedFlagSource(flag)}
              accessibilityRole="button"
              accessibilityLabel={`Cảnh báo cờ đỏ: ${sanitizeTextVi(flag.flag_title_vn, formatRedFlagCodeLabelVi(flag.flag_code))}`}
              style={({ pressed }) => [
                styles.listRow,
                {
                  backgroundColor: pressed
                    ? colors.surface.surfaceHover
                    : colors.surface.surfaceMuted,
                  borderColor: colors.border.default,
                  borderRadius: radius.md,
                  padding: spacing["2_5"],
                  gap: spacing[2],
                },
              ]}
            >
              <View style={styles.flexOne}>
                <Text
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.bodyCompact.fontSize,
                    fontWeight: "600",
                  }}
                >
                  {sanitizeTextVi(
                    flag.flag_title_vn,
                    formatRedFlagCodeLabelVi(flag.flag_code),
                  )}
                </Text>
                <Text
                  numberOfLines={2}
                  style={{
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    marginTop: 2,
                  }}
                >
                  {sanitizeTextVi(flag.explanation_text_vn, "Chạm để xem bằng chứng chi tiết")}
                </Text>
              </View>
              <ChevronRightIcon size={16} color={colors.ink.subtle} />
            </Pressable>
          ))
        )}
      </View>

      {/* Primary Tear-Sheet PDF CTA */}
      <Button
        testID="s08-overview-tear-sheet-btn"
        title="Xuất báo cáo PDF (Tear-Sheet)"
        variant="primary"
        size="md"
        fullWidth
        onPress={onOpenTearSheet}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
  },
  heroCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  heroMetricRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  heroLeftCol: {
    flexShrink: 1,
    minWidth: 0,
    gap: 4,
  },
  heroBadgesRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
  },
  sparklineBox: {
    flex: 1,
    minWidth: 110,
    maxWidth: 168,
  },
  sourceTag: {
    flexDirection: "row",
    alignItems: "center",
  },
  kpiRow: {
    flexDirection: "row",
    alignItems: "stretch",
  },
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  sectionHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  listRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
