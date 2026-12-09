import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type {
  CompanyBondSignalsResponse,
  CompanyFilingItem,
  CompanyMarketOverlayResponse,
  CompanyProfileResponse,
  MLScoreItem,
  PeriodView,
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
  formatAuditOpinionLabelVi,
  formatAuditStatusLabelVi,
  formatMertonDtdFlagLabelVi,
  formatRedFlagCodeLabelVi,
  getCatalogRatioLabelVi,
  getRatioStatusFlagMetaVi,
  isCatalogRatioName,
} from "@/compliance/ratio-lineage-catalog";
import {
  Button,
  ChevronRightIcon,
  ErrorRetry,
  NegativeEquityNote,
  RiskTierBadge,
  SegmentedTabs,
  SkeletonShimmer,
  type TabOption,
} from "@/components";
import { BondWallSvg } from "@/components/charts/bond-wall-svg";
import { CapitalStructureSvg } from "@/components/charts/capital-structure-svg";
import { GrowthComboSvg } from "@/components/charts/growth-combo-svg";
import { PriceRiskOverlaySvg } from "@/components/charts/price-risk-overlay-svg";
import { SparklineSvg, type SparklinePoint } from "@/components/charts/sparkline-svg";
import { ScoreDots } from "@/components/finance-visuals";
import type { PeriodType } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  MINUS_SIGN,
  MULTIPLY_SIGN,
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatIntegerVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentPointsVi,
  formatPercentVi,
  formatVndBillionsVi,
  formatVndPerShareVi,
} from "@/utils/format-vn";
import { buildShapNarrativeVi } from "@/utils/shap-narrative";
import {
  deduplicateRedFlags,
  extractNonOriginalRevisionReason,
  formatAuditStatusSummaryVi,
  formatMarketPbValueVi,
  parseShapExplanation,
  resolveMlFeatureFormatType,
  selectMertonOverlayPoint,
} from "../company-dossier-utils";

type StoryTab = "growth" | "capital";

const STORY_TABS: readonly TabOption<StoryTab>[] = [
  { key: "growth", label: "Tăng trưởng", testID: "s08-story-growth" },
  { key: "capital", label: "Cơ cấu vốn", testID: "s08-story-capital" },
];

export interface OverviewTabProps {
  readonly ticker: string;
  readonly periodLabel: string;
  readonly periodType?: PeriodType;
  readonly exchange?: string | null;
  readonly mlScores: readonly MLScoreItem[];
  readonly latestMl: MLScoreItem | null;
  readonly latestRatioRow: Record<string, unknown> | null;
  readonly activeRedFlags: readonly RedFlagItem[];
  readonly bondSignals?: CompanyBondSignalsResponse;
  readonly bondSignalsLoading?: boolean;
  readonly bondSignalsError?: boolean;
  readonly bondSignalsErrorMessage?: string;
  readonly onRetryBondSignals?: () => void;
  readonly marketOverlay?: CompanyMarketOverlayResponse;
  readonly marketOverlayLoading?: boolean;
  readonly marketOverlayError?: boolean;
  readonly marketOverlayErrorMessage?: string;
  readonly onRetryMarketOverlay?: () => void;
  readonly growthSeries?: CompanyProfileResponse["growth_series"];
  readonly growthLoading?: boolean;
  readonly effectiveGrowthView?: PeriodView;
  readonly onChangeGrowthLocalView?: (next: "TTM" | "Quarterly") => void;
  readonly capitalStructureSeries?: CompanyProfileResponse["capital_structure_series"];
  readonly latestFiling?: CompanyFilingItem | null;
  readonly filingsLoading?: boolean;
  readonly onSelectQualityTab: () => void;
  readonly onSelectFilingsTab?: () => void;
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

const isFiniteNum = (v: number | null | undefined): v is number =>
  typeof v === "number" && Number.isFinite(v);

function computeRangeStats(values: readonly number[]): { min: number; median: number; max: number } | null {
  if (values.length < 2) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  const median = sorted.length % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  return { min: sorted[0], median, max: sorted[sorted.length - 1] };
}

export function OverviewTab({
  ticker,
  periodLabel,
  periodType = "QUARTER",
  exchange,
  mlScores,
  latestMl,
  latestRatioRow,
  activeRedFlags,
  bondSignals,
  bondSignalsLoading = false,
  bondSignalsError = false,
  bondSignalsErrorMessage,
  onRetryBondSignals,
  marketOverlay,
  marketOverlayLoading = false,
  marketOverlayError = false,
  marketOverlayErrorMessage,
  onRetryMarketOverlay,
  growthSeries = [],
  growthLoading = false,
  effectiveGrowthView = "TTM",
  onChangeGrowthLocalView,
  capitalStructureSeries = [],
  latestFiling = null,
  filingsLoading = false,
  onSelectQualityTab,
  onSelectFilingsTab,
  onOpenTearSheet,
  onOpenSource,
  onOpenModelSource,
  onOpenRedFlagSource,
}: OverviewTabProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [storyTab, setStoryTab] = useState<StoryTab>("growth");

  const sansCaption = { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize };
  const monoCaption = [TABULAR_NUMS_STYLE, { fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }];

  const sortedMl = useMemo(
    () => [...(mlScores ?? [])].sort((a, b) => a.period_end_date.localeCompare(b.period_end_date)),
    [mlScores],
  );
  const prevMl = useMemo(() => {
    if (!latestMl || sortedMl.length < 2) return null;
    const idx = sortedMl.findIndex((m) => m.period_end_date === latestMl.period_end_date);
    return idx > 0 ? sortedMl[idx - 1] : null;
  }, [latestMl, sortedMl]);

  const zStats = useMemo(
    () => computeRangeStats(sortedMl.slice(-10).map((m) => m.altman_z_double_prime).filter(isFiniteNum)),
    [sortedMl],
  );

  const pdVal = latestMl?.calibrated_distress_prob;
  const pdFormatted = formatPercentVi(pdVal, { decimals: 1 });
  const zVal = latestMl?.altman_z_double_prime;
  const mVal = latestMl?.beneish_m8_score;
  const fVal = latestMl?.piotroski_f_score;

  const pdDelta = isFiniteNum(pdVal) && isFiniteNum(prevMl?.calibrated_distress_prob)
    ? pdVal - prevMl.calibrated_distress_prob
    : null;
  const zDelta = isFiniteNum(zVal) && isFiniteNum(prevMl?.altman_z_double_prime)
    ? zVal - prevMl.altman_z_double_prime
    : null;
  const fDelta = isFiniteNum(fVal) && isFiniteNum(prevMl?.piotroski_f_score)
    ? fVal - prevMl.piotroski_f_score
    : null;

  const liftText = isFiniteNum(latestMl?.relative_risk_lift)
    ? `${formatNumberVi(latestMl.relative_risk_lift, 1)}${MULTIPLY_SIGN} TB thị trường`
    : null;
  const topPctText = isFiniteNum(latestMl?.risk_market_percentile)
    ? `An toàn hơn ${formatIntegerVi(Math.max(0, Math.min(99, Math.round(100 - latestMl.risk_market_percentile))))}% DN`
    : null;

  const pdSparklinePoints = useMemo<readonly SparklinePoint[]>(
    () => sortedMl.map((item) => ({ label: item.period_end_date, value: item.calibrated_distress_prob })),
    [sortedMl],
  );
  const sparklineTone =
    latestMl?.risk_tier === "R4" || latestMl?.risk_tier === "R5"
      ? "high"
      : latestMl?.risk_tier === "R3"
        ? "mid"
        : latestMl?.risk_tier === "R1" || latestMl?.risk_tier === "R2"
          ? "low"
          : "brand";

  const latestVal = useMemo(() => selectMertonOverlayPoint(marketOverlay), [marketOverlay]);
  const eodPrice = isFiniteNum(latestVal?.close_adj) ? latestVal.close_adj : null;
  const dailyChangeDecimal = useMemo(() => {
    const pts = marketOverlay?.price_series ?? [];
    if (pts.length < 2) return null;
    const sorted = [...pts].sort((a, b) => a.trade_date.localeCompare(b.trade_date));
    const prev = sorted[sorted.length - 2]?.close_adj;
    const cur = sorted[sorted.length - 1]?.close_adj;
    if (!isFiniteNum(prev) || !isFiniteNum(cur) || Math.abs(prev) < 1e-6) return null;
    return (cur - prev) / Math.abs(prev);
  }, [marketOverlay?.price_series]);

  const roeTotalRaw = typeof latestRatioRow?.roe_total === "number" ? latestRatioRow.roe_total : null;
  const roeTotalFlag = typeof latestRatioRow?.roe_total_flag === "string" ? latestRatioRow.roe_total_flag : null;
  const roePeriodEndDate = typeof latestRatioRow?.period_end_date === "string" ? latestRatioRow.period_end_date : undefined;
  const roeNegLabel = formatNegativeEquityLabel(roeTotalFlag);
  const hasRoe = roeTotalRaw !== null || roeNegLabel !== null;
  const roeDisplay = roeNegLabel ?? formatPercentVi(roeTotalRaw, { decimals: 1 });

  const beneishSubtitle = useMemo(() => {
    if (!latestMl) return "Chưa có dữ liệu";
    if (latestMl.beneish_flag && latestMl.beneish_flag !== "VALID") {
      return getRatioStatusFlagMetaVi(latestMl.beneish_flag).label;
    }
    return "Ngưỡng sàng lọc ≤ −1,78";
  }, [latestMl]);

  const fScoreDisplay = isFiniteNum(fVal) ? `${formatIntegerVi(fVal)}/9` : "—";
  const dedupedRedFlags = useMemo(() => deduplicateRedFlags(activeRedFlags), [activeRedFlags]);

  const shap = useMemo(() => parseShapExplanation(latestMl), [latestMl]);
  const shapNarrative = useMemo(() => buildShapNarrativeVi(shap), [shap]);
  const topShapChips = useMemo(() => {
    if (!shap) return [];
    return [
      ...(shap.top_risk_increasing ?? []).slice(0, 2).map((d) => ({ ...d, dir: "up" as const })),
      ...(shap.top_risk_decreasing ?? []).slice(0, 2).map((d) => ({ ...d, dir: "down" as const })),
    ].filter((d) => isFiniteNum(d.shap_delta));
  }, [shap]);

  const hasPe = isFiniteNum(latestVal?.pe_ttm) && (!latestVal?.pe_flag || latestVal.pe_flag === "VALID");
  const hasDtd =
    isFiniteNum(latestVal?.merton_dtd) && (!latestVal?.dtd_flag || latestVal.dtd_flag === "VALID");
  const dtdDisplay = hasDtd
    ? `${formatNumberVi(latestVal?.merton_dtd, 2)} σ`
    : latestVal?.dtd_flag === "ZERO_FINANCIAL_DEBT"
      ? "Không nợ vay"
      : "—";

  const auditSummaryText = latestFiling
    ? formatAuditStatusSummaryVi(
        formatAuditStatusLabelVi(latestFiling.audit_status),
        formatAuditOpinionLabelVi(latestFiling.audit_opinion),
        latestFiling.audit_opinion,
      )
    : null;
  const revisionReason = extractNonOriginalRevisionReason(latestFiling?.revision_reason);

  return (
    <View testID="s08-overview-panel" style={{ gap: spacing[3] }}>
      {/* 1. Hero EOD Price & Risk Strip */}
      <View
        testID="s08-hero-price-risk-strip"
        style={[
          styles.heroStrip,
          { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing.semantic.cardPadding, gap: spacing[2] },
        ]}
      >
        <View style={styles.flexOne}>
          <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "600" }]}>
            {latestVal?.trade_date ? `Giá EOD (${formatDateVi(latestVal.trade_date)})` : "Giá EOD (VND)"}
          </Text>
          <View style={[styles.priceRow, { gap: spacing[2] }]}>
            <Text
              selectable
              style={[
                TABULAR_NUMS_STYLE,
                { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.displayKpi.fontSize, lineHeight: typography.scale.displayKpi.lineHeight, fontWeight: "700" },
              ]}
            >
              {eodPrice !== null ? formatVndPerShareVi(eodPrice) : "—"}
            </Text>
            {dailyChangeDecimal !== null ? (
              <View style={[styles.signedPill, { backgroundColor: dailyChangeDecimal >= 0 ? colors.risk.lowSoft : colors.risk.highSoft, borderRadius: radius.sm }]}>
                <Text style={[...monoCaption, { color: dailyChangeDecimal >= 0 ? colors.market.up : colors.market.down, fontWeight: "700" }]}>
                  {formatPercentVi(dailyChangeDecimal, { signed: true, decimals: 1 })}
                </Text>
              </View>
            ) : null}
          </View>
        </View>

        <View style={styles.heroRiskRight}>
          <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "600" }]}>Rủi ro 1Y PD</Text>
          <View style={[styles.heroRiskValRow, { gap: spacing["1_5"] }]}>
            <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoKpi.fontSize, fontWeight: "700" }]}>
              {pdFormatted}
            </Text>
            <RiskTierBadge tier={latestMl?.risk_tier ?? null} compact />
          </View>
          {liftText ? (
            <Text style={[...monoCaption, { color: colors.ink.subtle }]}>{liftText}</Text>
          ) : null}
        </View>
      </View>

      {/* 2. Flagship Interactive Price + Risk Overlay Chart */}
      <PriceRiskOverlaySvg
        testID="s08-price-risk-overlay"
        ticker={ticker}
        overlay={marketOverlay}
        exchange={exchange}
        isLoading={marketOverlayLoading}
        isError={marketOverlayError}
        errorMessage={marketOverlayErrorMessage}
        onRetry={onRetryMarketOverlay}
      />

      {/* 3. Flat Hairline 2×2 PIT Valuation Grid */}
      <View
        testID="s08-pit-valuation-grid"
        style={[styles.hairlineGrid, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg }]}
      >
        <View style={[styles.gridRow, { borderBottomColor: colors.border.default }]}>
          <View style={[styles.gridCell, styles.gridCellLeft, { borderRightColor: colors.border.default, padding: spacing[3] }]}>
            <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "600" }]}>Vốn hóa PIT</Text>
            <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoKpi.fontSize, fontWeight: "700" }]}>
              {formatVndBillionsVi(latestVal?.market_cap_vnd, { decimals: 1, withUnit: true })}
            </Text>
            <Text numberOfLines={1} style={[sansCaption, { color: colors.ink.subtle }]}>
              {latestVal?.trade_date ? `Phiên ${formatDateVi(latestVal.trade_date)}` : "Chưa có dữ liệu EOD"}
            </Text>
          </View>
          <View style={[styles.gridCell, { padding: spacing[3] }]}>
            <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "600" }]}>P/E (TTM)</Text>
            <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoKpi.fontSize, fontWeight: "700" }]}>
              {hasPe ? formatMultipleVi(latestVal?.pe_ttm, 2) : "—"}
            </Text>
            <Text numberOfLines={1} style={[sansCaption, { color: colors.ink.subtle }]}>
              {isFiniteNum(latestVal?.close_raw) ? `Giá gốc ${formatVndPerShareVi(latestVal?.close_raw)}` : "Point-in-Time"}
            </Text>
          </View>
        </View>
        <View style={styles.gridRowLast}>
          <View style={[styles.gridCell, styles.gridCellLeft, { borderRightColor: colors.border.default, padding: spacing[3] }]}>
            <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "600" }]}>P/B</Text>
            <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoKpi.fontSize, fontWeight: "700" }]}>
              {formatMarketPbValueVi(latestVal?.pb_ratio, latestVal?.pb_flag)}
            </Text>
            <Text numberOfLines={1} style={[sansCaption, { color: colors.ink.subtle }]}>Giá / VCSH mẹ</Text>
          </View>
          <View style={[styles.gridCell, { padding: spacing[3] }]}>
            <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "600" }]}>Merton DTD</Text>
            <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoKpi.fontSize, fontWeight: "700" }]}>
              {dtdDisplay}
            </Text>
            <Text numberOfLines={1} style={[...monoCaption, { color: colors.ink.subtle }]}>
              {isFiniteNum(latestVal?.naive_edf)
                ? `EDF ${formatPercentVi(latestVal.naive_edf, { decimals: 2 })}`
                : formatMertonDtdFlagLabelVi(latestVal?.dtd_flag)}
            </Text>
          </View>
        </View>
      </View>

      {/* 4. Flat Hairline 2×2 Quantitative Verdict Grid + ROE Quick Lineage */}
      <View
        testID="s08-verdict-grid"
        style={[styles.hairlineGrid, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg }]}
      >
        <View style={[styles.gridRow, { borderBottomColor: colors.border.default }]}>
          <Pressable
            testID="s08-kpi-1ypd"
            disabled={!latestMl}
            onPress={() => latestMl && onOpenModelSource("Xác suất kiệt quệ 1 năm (1Y PD)", "Xác suất hiệu chỉnh 12 tháng", pdFormatted, latestMl)}
            accessibilityRole={latestMl ? "button" : "text"}
            accessibilityLabel={`Xác suất kiệt quệ 1 năm: ${pdFormatted}`}
            style={({ pressed }) => [
              styles.gridCell,
              styles.gridCellLeft,
              { borderRightColor: colors.border.default, padding: spacing[3], backgroundColor: pressed ? colors.surface.surfaceHover : "transparent" },
            ]}
          >
            <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "600" }]}>1Y PD (Kiệt quệ)</Text>
            <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoKpi.fontSize, fontWeight: "700" }]}>
              {pdFormatted}
            </Text>
            {pdDelta !== null ? (
              <Text style={[...monoCaption, { color: pdDelta > 0.005 ? colors.risk.high : pdDelta < -0.005 ? colors.risk.low : colors.ink.subtle }]}>
                {formatPercentPointsVi(pdDelta, 1)}
              </Text>
            ) : null}
            {topPctText ? <Text numberOfLines={1} style={[sansCaption, { color: colors.ink.subtle }]}>{topPctText}</Text> : null}
            <View style={{ marginTop: 2 }}>
              <SparklineSvg
                testID="s08-pd-sparkline"
                points={pdSparklinePoints}
                height={26}
                tone={sparklineTone}
                accessibilityLabel={`Xu hướng xác suất kiệt quệ 1 năm của ${ticker}: hiện tại ${pdFormatted}`}
                emptyLabel="Chưa đủ dữ liệu kỳ"
              />
            </View>
          </Pressable>

          <Pressable
            testID="s08-kpi-altman"
            disabled={!latestMl}
            onPress={() => latestMl && onOpenModelSource("Điểm số Altman Z″", "Chỉ số Z″ thị trường mới nổi", formatNumberVi(zVal, 2), latestMl)}
            accessibilityRole={latestMl ? "button" : "text"}
            accessibilityLabel={`Altman Z phẩy phẩy: ${formatNumberVi(zVal, 2)}`}
            style={({ pressed }) => [
              styles.gridCell,
              { padding: spacing[3], backgroundColor: pressed ? colors.surface.surfaceHover : "transparent" },
            ]}
          >
            <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "600" }]}>Altman Z″</Text>
            <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoKpi.fontSize, fontWeight: "700" }]}>
              {formatNumberVi(zVal, 2)}
            </Text>
            <Text style={[sansCaption, { color: latestMl?.altman_zone === "SAFE_ZONE" ? colors.risk.low : latestMl?.altman_zone === "DISTRESS_ZONE" ? colors.risk.high : colors.risk.mid, fontWeight: "600" }]}>
              {latestMl?.altman_zone ? (ALTMAN_ZONE_LABELS_VI[latestMl.altman_zone] ?? "Định lượng") : "Chưa có dữ liệu"}
            </Text>
            {zDelta !== null ? (
              <Text style={[...monoCaption, { color: zDelta >= 0 ? colors.risk.low : colors.risk.high }]}>
                {`${zDelta >= 0 ? "+" : MINUS_SIGN}${formatNumberVi(Math.abs(zDelta), 2)} so kỳ trước`}
              </Text>
            ) : null}
            {zStats ? (
              <Text numberOfLines={1} style={[...monoCaption, { color: colors.ink.subtle }]}>
                {`${formatNumberVi(zStats.min, 1)} · ${formatNumberVi(zStats.median, 1)} · ${formatNumberVi(zStats.max, 1)}`}
              </Text>
            ) : null}
          </Pressable>
        </View>

        <View style={[styles.gridRow, { borderBottomColor: colors.border.default }]}>
          <Pressable
            testID="s08-kpi-fscore"
            disabled={!latestMl}
            onPress={() => latestMl && onOpenModelSource("Điểm số Piotroski F-Score", "Tổng điểm 9 tiêu chí cơ bản", fScoreDisplay, latestMl)}
            accessibilityRole={latestMl ? "button" : "text"}
            accessibilityLabel={`Piotroski F-Score: ${fScoreDisplay}`}
            style={({ pressed }) => [
              styles.gridCell,
              styles.gridCellLeft,
              { borderRightColor: colors.border.default, padding: spacing[3], backgroundColor: pressed ? colors.surface.surfaceHover : "transparent" },
            ]}
          >
            <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "600" }]}>Piotroski F-Score</Text>
            <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoKpi.fontSize, fontWeight: "700" }]}>
              {fScoreDisplay}
            </Text>
            <ScoreDots
              testID="s08-fscore-dots"
              score={fVal}
              validComponents={latestMl?.piotroski_valid_components_count}
              naReason={latestMl?.piotroski_na_reason}
            />
            {fDelta !== null ? (
              <Text style={[...monoCaption, { color: fDelta >= 0 ? colors.risk.low : colors.risk.high }]}>
                {`${fDelta >= 0 ? "+" : MINUS_SIGN}${Math.abs(fDelta)} điểm`}
              </Text>
            ) : null}
          </Pressable>

          <Pressable
            testID="s08-kpi-beneish"
            disabled={!latestMl}
            onPress={() => latestMl && onOpenModelSource("Điểm số Beneish M-Score", "Chỉ báo khả năng điều chỉnh lợi nhuận", formatNumberVi(mVal, 2), latestMl)}
            accessibilityRole={latestMl ? "button" : "text"}
            accessibilityLabel={`Beneish M-Score: ${formatNumberVi(mVal, 2)}`}
            style={({ pressed }) => [
              styles.gridCell,
              { padding: spacing[3], backgroundColor: pressed ? colors.surface.surfaceHover : "transparent" },
            ]}
          >
            <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "600" }]}>Beneish M-Score</Text>
            <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoKpi.fontSize, fontWeight: "700" }]}>
              {formatNumberVi(mVal, 2)}
            </Text>
            <Text numberOfLines={2} style={[sansCaption, { color: latestMl?.beneish_flag === "HIGH_MANIPULATION_RISK_SCREEN" ? colors.risk.high : colors.ink.muted, fontWeight: "600" }]}>
              {beneishSubtitle}
            </Text>
            <Text numberOfLines={1} style={[sansCaption, { color: colors.ink.subtle }]}>Ngưỡng −1,78</Text>
          </Pressable>
        </View>

        <Pressable
          testID="s08-kpi-roe-total"
          disabled={!hasRoe}
          onPress={() => {
            if (!hasRoe) return;
            onOpenSource({
              kind: "ratio",
              ratioName: "roe_total",
              ticker,
              periodEndDate: roePeriodEndDate,
              labelVi: getCatalogRatioLabelVi("roe_total"),
              displayValue: roeDisplay,
              formatType: "PERCENT",
            });
          }}
          accessibilityRole={hasRoe ? "button" : "text"}
          accessibilityLabel={`ROE Tổng: ${roeDisplay}`}
          style={({ pressed }) => [
            styles.roeFooterRow,
            { paddingHorizontal: spacing[3], paddingVertical: spacing["2_5"], backgroundColor: pressed ? colors.surface.surfaceHover : "transparent" },
          ]}
        >
          <View style={styles.flexOne}>
            <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "600" }]}>ROE Tổng (VCSH bình quân)</Text>
            <Text style={[sansCaption, { color: colors.ink.subtle }]}>{hasRoe ? "Chạm xem công thức" : "Chưa có dữ liệu"}</Text>
          </View>
          <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700" }]}>
            {roeDisplay}
          </Text>
          {hasRoe ? <ChevronRightIcon size={15} color={colors.ink.subtle} /> : null}
        </Pressable>
      </View>

      {roeTotalFlag === NEGATIVE_EQUITY_FLAG ? (
        <NegativeEquityNote flag={roeTotalFlag} metricName="ROE Tổng" />
      ) : null}

      {/* 5. Visual Financial Storytelling Card (Growth | Capital Structure) */}
      <View
        testID="s08-storytelling-card"
        style={[styles.card, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing.semantic.cardPadding, gap: spacing[2] }]}
      >
        <SegmentedTabs
          testID="s08-story-tabs"
          options={STORY_TABS}
          value={storyTab}
          onChange={setStoryTab}
        />
        {storyTab === "growth" ? (
          <GrowthComboSvg
            ticker={ticker}
            points={growthSeries}
            periodType={periodType}
            localPeriodView={effectiveGrowthView}
            onChangeLocalPeriodView={onChangeGrowthLocalView}
            isLoading={growthLoading}
          />
        ) : (
          <CapitalStructureSvg
            ticker={ticker}
            points={capitalStructureSeries}
            periodType={periodType}
          />
        )}
      </View>

      {/* 6. SHAP Key Drivers + Vietnamese Narrative */}
      {(topShapChips.length > 0 || shapNarrative.length > 0) ? (
        <View
          testID="s08-shap-narrative-card"
          style={[styles.card, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing.semantic.cardPadding, gap: spacing[2] }]}
        >
          <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "600" }}>
            Nhân tố định lượng chính (SHAP)
          </Text>

          {topShapChips.length > 0 ? (
            <View style={[styles.shapChipWrap, { gap: spacing["1_5"] }]}>
              {topShapChips.map((drv, idx) => {
                const isUp = drv.dir === "up";
                const label = sanitizeTextVi(drv.display_name_vn, "Chỉ tiêu");
                return (
                  <Pressable
                    key={`${drv.feature}-${idx}`}
                    testID={`s08-shap-chip-${idx}`}
                    onPress={() => {
                      if (isCatalogRatioName(drv.feature)) {
                        onOpenSource({
                          kind: "ratio",
                          ratioName: drv.feature,
                          ticker,
                          periodEndDate: latestMl?.period_end_date,
                          labelVi: getCatalogRatioLabelVi(drv.feature),
                          formatType: resolveMlFeatureFormatType(drv.feature),
                        });
                      } else if (latestMl) {
                        onOpenModelSource(label, "Đóng góp SHAP", formatNumberVi(drv.shap_delta, 3), latestMl);
                      }
                    }}
                    accessibilityRole="button"
                    accessibilityLabel={`Xem nguồn nhân tố ${label}`}
                    style={[
                      styles.shapChip,
                      { backgroundColor: isUp ? colors.risk.highSoft : colors.risk.lowSoft, borderRadius: radius.pill, paddingHorizontal: spacing[2], paddingVertical: 4 },
                    ]}
                  >
                    <Text numberOfLines={1} style={[sansCaption, { color: isUp ? colors.risk.high : colors.risk.low, fontWeight: "600" }]}>
                      {`${label} (${drv.shap_delta >= 0 ? "+" : MINUS_SIGN}${formatNumberVi(Math.abs(drv.shap_delta), 2)})`}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
          ) : null}

          {shapNarrative.length > 0 ? (
            <View style={{ gap: spacing[1] }}>
              {shapNarrative.slice(0, 4).map((sentence, idx) => (
                <Text
                  key={idx}
                  style={[sansCaption, { color: colors.ink.muted, lineHeight: typography.scale.bodyCompact.lineHeight }]}
                >
                  {`• ${sentence}`}
                </Text>
              ))}
            </View>
          ) : null}
        </View>
      ) : null}

      {/* 7. Bond Maturity Wall */}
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

      {/* 8. Compact Hairline Red Flags & Latest Audit Strip */}
      <View
        style={[styles.card, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing.semantic.cardPadding, gap: spacing[2] }]}
      >
        <View style={styles.sectionHeaderRow}>
          <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "600", flex: 1 }}>
            {`Cờ đỏ kế toán kỳ ${periodLabel} (${dedupedRedFlags.length}/10)`}
          </Text>
          <Button title="Xem Chất lượng" variant="ghost" size="sm" onPress={onSelectQualityTab} />
        </View>

        {dedupedRedFlags.length === 0 ? (
          <Text style={[sansCaption, { color: colors.risk.low, fontWeight: "600" }]}>
            Chưa ghi nhận cảnh báo cờ đỏ trong kỳ đang chọn.
          </Text>
        ) : (
          <View style={[styles.hairlineList, { borderTopColor: colors.border.default }]}>
            {dedupedRedFlags.slice(0, 3).map((flag, idx) => {
              const sev = flag.severity.toUpperCase();
              const sevTone = sev === "CRITICAL" || sev === "HIGH" ? colors.risk.high : sev === "MEDIUM" ? colors.risk.mid : colors.ink.muted;
              const sevLabel = sev === "CRITICAL" ? "Nghiêm trọng" : sev === "HIGH" ? "Mức cao" : sev === "MEDIUM" ? "Trung bình" : "Lưu ý";
              return (
                <Pressable
                  key={`${flag.flag_code}-${idx}`}
                  testID={`s08-red-flag-item-${idx}`}
                  onPress={() => onOpenRedFlagSource(flag)}
                  accessibilityRole="button"
                  accessibilityLabel={`Cảnh báo cờ đỏ: ${sanitizeTextVi(flag.flag_title_vn, formatRedFlagCodeLabelVi(flag.flag_code))}`}
                  style={({ pressed }) => [
                    styles.hairlineRow,
                    { borderBottomColor: colors.border.default, paddingVertical: spacing[2], gap: spacing[2], backgroundColor: pressed ? colors.surface.surfaceHover : "transparent" },
                  ]}
                >
                  <View style={styles.flexOne}>
                    <View style={[styles.flagTitleRow, { gap: spacing["1_5"] }]}>
                      <Text numberOfLines={1} style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, fontWeight: "600", flex: 1 }}>
                        {sanitizeTextVi(flag.flag_title_vn, formatRedFlagCodeLabelVi(flag.flag_code))}
                      </Text>
                      <Text style={[sansCaption, { color: sevTone, fontWeight: "700" }]}>{sevLabel}</Text>
                    </View>
                    <Text numberOfLines={2} style={[sansCaption, { color: colors.ink.muted, marginTop: 2 }]}>
                      {sanitizeTextVi(flag.explanation_text_vn, "Chạm để xem bằng chứng chi tiết")}
                    </Text>
                  </View>
                  <ChevronRightIcon size={15} color={colors.ink.subtle} />
                </Pressable>
              );
            })}
          </View>
        )}

        {/* Latest Audit & Filing Strip */}
        <View
          testID="s08-latest-audit-strip"
          style={[styles.auditStrip, { borderTopColor: colors.border.default, paddingTop: spacing[2], gap: spacing[1] }]}
        >
          <View style={styles.sectionHeaderRow}>
            <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "700" }]}>
              Kiểm toán &amp; Hồ sơ công bố gần nhất
            </Text>
            {onSelectFilingsTab ? (
              <Pressable onPress={onSelectFilingsTab} hitSlop={8} accessibilityRole="button" accessibilityLabel="Mở lịch sử hồ sơ công bố">
                <Text style={[sansCaption, { color: colors.brand.accentInk, fontWeight: "600" }]}>Lịch sử →</Text>
              </Pressable>
            ) : null}
          </View>
          {filingsLoading && !latestFiling ? (
            <Text style={[sansCaption, { color: colors.ink.subtle }]}>Đang tải thông tin kiểm toán...</Text>
          ) : !latestFiling ? (
            <Text style={[sansCaption, { color: colors.ink.subtle }]}>Chưa ghi nhận chi tiết hồ sơ cho phạm vi báo cáo này.</Text>
          ) : (
            <Text style={[TABULAR_NUMS_STYLE, sansCaption, { color: colors.ink.primary }]}>
              {`${formatDateVi(latestFiling.period_end_date)} · ${auditSummaryText ?? "Theo hồ sơ BCTC"}${latestFiling.has_restatement ? " · Có hồi tố" : ""}${revisionReason ? ` (${sanitizeTextVi(revisionReason, "")})` : ""}`}
            </Text>
          )}
        </View>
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
  flexOne: { flex: 1, minWidth: 0 },
  heroStrip: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", borderWidth: 1, borderCurve: "continuous" },
  priceRow: { flexDirection: "row", alignItems: "center", flexWrap: "wrap", marginTop: 2 },
  signedPill: { paddingHorizontal: 6, paddingVertical: 2, borderCurve: "continuous" },
  heroRiskRight: { alignItems: "flex-end", gap: 2, flexShrink: 0 },
  heroRiskValRow: { flexDirection: "row", alignItems: "center" },
  hairlineGrid: { borderWidth: 1, borderCurve: "continuous", overflow: "hidden" },
  gridRow: { flexDirection: "row", borderBottomWidth: StyleSheet.hairlineWidth },
  gridRowLast: { flexDirection: "row" },
  gridCell: { flex: 1, minWidth: 0, gap: 2 },
  gridCellLeft: { borderRightWidth: StyleSheet.hairlineWidth },
  roeFooterRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  shapChipWrap: { flexDirection: "row", flexWrap: "wrap" },
  shapChip: { maxWidth: "100%" },
  sectionHeaderRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  hairlineList: { borderTopWidth: StyleSheet.hairlineWidth },
  hairlineRow: { flexDirection: "row", alignItems: "center", borderBottomWidth: StyleSheet.hairlineWidth },
  flagTitleRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  auditStrip: { borderTopWidth: StyleSheet.hairlineWidth },
});
