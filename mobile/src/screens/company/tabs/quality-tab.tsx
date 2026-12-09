import React, { useEffect, useMemo, useRef, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { ApiError } from "@/api/client";
import type {
  CompanyProfileResponse,
  MLScoreItem,
  RedFlagItem,
  SourceDrawerRequest,
} from "@/api/queries/company";
import {
  useSubmitHitlFeedbackMutation,
  type HitlFeedbackRequest,
  type RedFlagDictionaryItem,
} from "@/api/queries/private-b2b-ops";
import { sanitizeClientError } from "@/api/sanitizer";
import { useSession } from "@/auth/session-provider";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  PIOTROSKI_CRITERIA_META_VI,
  formatPiotroskiNaReasonVi,
  formatRedFlagCodeLabelVi,
  getBeneishFlagMetaVi,
  getCatalogRatioLabelVi,
  getRatioStatusFlagMetaVi,
  type CatalogRatioName,
} from "@/compliance/ratio-lineage-catalog";
import {
  Button,
  CheckCircleIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  ContinuitySheet,
  ContinuitySheetScrollView,
  ContinuitySheetTextInput,
  FileCheckIcon,
  useToast,
  type ContinuitySheetRef,
} from "@/components";
import { CoreEarningsTrendSvg } from "@/components/charts/core-earnings-trend-svg";
import { ScoreDots } from "@/components/finance-visuals";
import { RedFlagAccordionRow } from "@/components/red-flag-accordion-row";
import type { PeriodType } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatIntegerVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentVi,
  formatPeriodLabelVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";
import { deduplicateRedFlags } from "../company-dossier-utils";

export type DictionaryRedFlagItem = RedFlagDictionaryItem;
type CoreEarningsPoint = CompanyProfileResponse["core_earnings_series"][number];
type HitlVerdict = HitlFeedbackRequest["verdict"];
type HitlReasonCategory = HitlFeedbackRequest["reason_category"];

export interface QualityTabProps {
  readonly ticker: string;
  readonly periodType: PeriodType;
  readonly periodEndDate?: string | null;
  readonly coreEarningsSeries?: readonly CoreEarningsPoint[];
  readonly latestRatioRow: Record<string, unknown> | null;
  readonly latestMl: MLScoreItem | null;
  readonly activeRedFlags: readonly RedFlagItem[];
  readonly dictionaryRedFlags?: readonly DictionaryRedFlagItem[];
  readonly icbCodeLevel2?: string | null;
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
  readonly onOpenModelSource: (
    title: string,
    primaryLabel: string,
    primaryValue: string,
    ml: MLScoreItem,
  ) => void;
  readonly onOpenRedFlagSource: (flag: RedFlagItem) => void;
}

const BENEISH_COMPONENTS: readonly {
  readonly code: string;
  readonly labelVi: string;
  readonly proxyRatioName?: CatalogRatioName;
  readonly proxyLabelVi?: string;
  readonly formatType?: "PERCENT" | "DAYS" | "MULTIPLE";
}[] = [
  { code: "DSRI", labelVi: "Chỉ số phải thu / Doanh thu", proxyRatioName: "dso", proxyLabelVi: "DSO", formatType: "DAYS" },
  { code: "GMI", labelVi: "Chỉ số suy giảm biên gộp", proxyRatioName: "gross_margin", proxyLabelVi: "Biên gộp", formatType: "PERCENT" },
  { code: "AQI", labelVi: "Chỉ số chất lượng tài sản dài hạn" },
  { code: "SGI", labelVi: "Chỉ số tăng trưởng doanh thu", proxyRatioName: "revenue_growth_yoy", proxyLabelVi: "Tăng trưởng DT", formatType: "PERCENT" },
  { code: "DEPI", labelVi: "Chỉ số tỷ lệ khấu hao TSCĐ" },
  { code: "SGAI", labelVi: "Chỉ số chi phí bán hàng & QLDN" },
  { code: "LVGI", labelVi: "Chỉ số đòn bẩy nợ phải trả", proxyRatioName: "liabilities_to_assets", proxyLabelVi: "Nợ / TS", formatType: "PERCENT" },
  { code: "TATA", labelVi: "Dồn tích kế toán / Tổng tài sản", proxyRatioName: "accruals_to_assets", proxyLabelVi: "Dồn tích / TS", formatType: "PERCENT" },
];

const HITL_REASON_OPTIONS: readonly { readonly value: HitlReasonCategory; readonly label: string }[] = [
  { value: "CONSTRUCTION_PROGRESS_BILLING", label: "Tiến độ xây dựng / nghiệm thu" },
  { value: "HOLDING_ASSOCIATE_DIVIDENDS", label: "Cổ tức công ty liên kết / holding" },
  { value: "SEASONAL_WORKING_CAPITAL", label: "Vốn lưu động theo mùa vụ" },
  { value: "TRANSIENT_CAPEX_EXPANSION", label: "Mở rộng CapEx ngắn hạn" },
  { value: "ACCOUNTING_RECLASSIFICATION", label: "Phân loại lại khoản mục" },
  { value: "CONFIRMED_FUNDAMENTAL_RISK", label: "Rủi ro nền tảng thực sự" },
  { value: "OTHER", label: "Lý do nghiệp vụ khác" },
];

const HITL_SHEET_SNAPS: (string | number)[] = ["76%", "92%"];

function readRowNumber(row: Record<string, unknown> | null, field: string): number | null {
  if (!row) return null;
  const val = row[field];
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

function useOptionalIsAuthenticated(): boolean {
  try {
    return useSession().status === "authenticated";
  } catch {
    return false;
  }
}

export function QualityTab({
  ticker,
  periodType,
  periodEndDate,
  coreEarningsSeries = [],
  latestRatioRow,
  latestMl,
  activeRedFlags,
  dictionaryRedFlags = [],
  icbCodeLevel2,
  onOpenSource,
  onOpenModelSource,
  onOpenRedFlagSource,
}: QualityTabProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const isAuthenticated = useOptionalIsAuthenticated();
  const submitHitlMutation = useSubmitHitlFeedbackMutation();

  const [showPassedRules, setShowPassedRules] = useState(false);
  const [feedbackFlag, setFeedbackFlag] = useState<RedFlagItem | null>(null);
  const [verdict, setVerdict] = useState<HitlVerdict>("BENIGN_DOMAIN_EXCEPTION");
  const [reasonCategory, setReasonCategory] = useState<HitlReasonCategory>("CONSTRUCTION_PROGRESS_BILLING");
  const [citationPage, setCitationPage] = useState("");
  const [note, setNote] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const hitlSheetRef = useRef<ContinuitySheetRef | null>(null);
  const hitlWasOpenRef = useRef(false);

  useEffect(() => {
    if (feedbackFlag) {
      hitlWasOpenRef.current = true;
      hitlSheetRef.current?.present();
    } else if (hitlWasOpenRef.current) {
      hitlWasOpenRef.current = false;
      hitlSheetRef.current?.dismiss();
    }
  }, [feedbackFlag]);

  const txt = useMemo(
    () => ({
      section: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "600" as const },
      label: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "600" as const },
      body: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize },
      cap: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize },
      capSemi: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" as const },
      capBold: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" as const },
      monoCap: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize },
      monoCapBold: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" as const },
      monoCell: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoCell.fontSize, fontWeight: "700" as const },
      kpi: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.displayKpi.fontSize, fontWeight: "700" as const },
      screenVal: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.screenTitle.fontSize, fontWeight: "700" as const },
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

  const sortedCore = useMemo(
    () => [...coreEarningsSeries].sort((a, b) => b.period_end_date.localeCompare(a.period_end_date)),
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
    typeof latestRatioRow?.period_end_date === "string" && latestRatioRow.period_end_date.trim().length > 0
      ? latestRatioRow.period_end_date
      : activeCoreDate;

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
      { ratioName: "core_operating_margin", label: "Biên LN cốt lõi", formatted: formatPercentVi(activeCore?.core_operating_margin, { decimals: 1 }), formatType: "PERCENT", periodEndDate: activeCoreDate, flag: activeCore?.core_operating_margin_flag },
      { ratioName: "core_to_ebt_ratio", label: "LN lõi / EBT", formatted: formatPercentVi(activeCore?.core_to_ebt_ratio, { decimals: 1 }), formatType: "PERCENT", periodEndDate: activeCoreDate, flag: activeCore?.core_to_ebt_ratio_flag },
      { ratioName: "non_core_distortion_to_assets", label: "Biến dạng phi lõi / TS", formatted: formatPercentVi(activeCore?.non_core_distortion_to_assets, { decimals: 1 }), formatType: "PERCENT", periodEndDate: activeCoreDate, flag: activeCore?.non_core_distortion_to_assets_flag },
      { ratioName: "accruals_to_assets", label: "Dồn tích / Tổng TS", formatted: formatPercentVi(readRowNumber(latestRatioRow, "accruals_to_assets"), { decimals: 1 }), formatType: "PERCENT", periodEndDate: latestRatioDate },
      { ratioName: "ocf_to_net_income", label: "CFO / LNST", formatted: formatMultipleVi(readRowNumber(latestRatioRow, "ocf_to_net_income"), 2), formatType: "MULTIPLE", periodEndDate: latestRatioDate },
    ],
    [activeCore, activeCoreDate, latestRatioDate, latestRatioRow],
  );

  const beneishMeta = useMemo(() => getBeneishFlagMetaVi(latestMl?.beneish_flag), [latestMl?.beneish_flag]);
  const beneishBadgeColors = useMemo(() => {
    if (beneishMeta.tone === "high") return { bg: colors.risk.highSoft, fg: colors.risk.high };
    if (beneishMeta.tone === "mid") return { bg: colors.risk.midSoft, fg: colors.risk.mid };
    if (beneishMeta.tone === "low") return { bg: colors.risk.lowSoft, fg: colors.risk.low };
    return { bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
  }, [beneishMeta.tone, colors]);

  const missingPiotroskiSet = useMemo(() => new Set<string>(latestMl?.piotroski_missing_criteria ?? []), [latestMl?.piotroski_missing_criteria]);
  const piotroskiNaReason = useMemo(() => formatPiotroskiNaReasonVi(latestMl?.piotroski_na_reason), [latestMl?.piotroski_na_reason]);
  const dedupedRedFlags = useMemo(() => deduplicateRedFlags(activeRedFlags), [activeRedFlags]);

  const totalRuleCount = dictionaryRedFlags.length > 0 ? dictionaryRedFlags.length : 10;
  const passedRules = useMemo(() => {
    if (dictionaryRedFlags.length === 0) return [];
    const activeCodes = new Set(dedupedRedFlags.map((f) => f.flag_code));
    return dictionaryRedFlags.filter((rule) => !activeCodes.has(rule.flag_code));
  }, [dedupedRedFlags, dictionaryRedFlags]);

  const openRatio = (ratioName: CatalogRatioName, displayValue: string, formatType: "PERCENT" | "MULTIPLE" | "DAYS", metricPeriodEndDate?: string) => {
    onOpenSource({ kind: "ratio", ratioName, ticker, periodEndDate: metricPeriodEndDate, labelVi: getCatalogRatioLabelVi(ratioName), displayValue, formatType });
  };

  const openFeedbackSheet = (flag: RedFlagItem) => {
    setFeedbackFlag(flag);
    setVerdict("BENIGN_DOMAIN_EXCEPTION");
    setReasonCategory("CONSTRUCTION_PROGRESS_BILLING");
    setCitationPage("");
    setNote("");
    setFormError(null);
  };

  const handleSubmitHitl = async () => {
    if (!feedbackFlag || submitHitlMutation.isPending) return;
    const trimmedNote = note.trim();
    if (trimmedNote.length < 3) {
      setFormError("Vui lòng nhập lập luận chuyên môn tối thiểu 3 ký tự.");
      return;
    }
    const parsedPage = citationPage.trim() ? Number.parseInt(citationPage.trim(), 10) : null;
    if (parsedPage !== null && (!Number.isFinite(parsedPage) || parsedPage < 1 || parsedPage > 5000)) {
      setFormError("Số trang thuyết minh phải nằm trong khoảng 1–5000.");
      return;
    }
    setFormError(null);
    try {
      await submitHitlMutation.mutateAsync({
        ticker,
        icb_code_level2: icbCodeLevel2 ?? null,
        period_end_date: feedbackFlag.period_end_date,
        signal_code: feedbackFlag.flag_code,
        verdict,
        reason_category: reasonCategory,
        note: trimmedNote,
        citation_page: parsedPage,
      });
      showToast(`Đã gửi phản hồi chuyên gia cho ${formatRedFlagCodeLabelVi(feedbackFlag.flag_code)}.`, "success");
      setFeedbackFlag(null);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setFormError(msg || "Không thể gửi phản hồi chuyên gia. Vui lòng thử lại.");
    }
  };

  const topFourMetrics = coreMetrics.slice(0, 4);
  const fifthMetric = coreMetrics[4];

  return (
    <View testID="s08-quality-panel" style={{ gap: spacing[3] }}>
      {/* 1. Core Earnings Trend & Hairline 2x2 Matrix */}
      <View testID="s11-core-earnings-card" style={cardSurface}>
        <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
          <Text style={[txt.section, { color: colors.ink.primary, flex: 1 }]}>
            Chất lượng lợi nhuận cốt lõi &amp; Dòng tiền
          </Text>
          {activeCore ? (
            <Text maxFontSizeMultiplier={1.5} style={[txt.capSemi, { color: colors.ink.muted }]}>
              {formatPeriodLabelVi(activeCore.period_end_date, periodType)}
            </Text>
          ) : null}
        </View>

        {sortedCore.length > 0 ? <CoreEarningsTrendSvg testID="s11-core-earnings-trend" series={sortedCore} periodType={periodType} /> : null}

        {activeCore ? (
          <View style={[styles.headlineStrip, { borderTopColor: colors.border.default, paddingTop: spacing[2] }]}>
            <Text style={[txt.cap, { color: colors.ink.muted }]}>Lợi nhuận hoạt động cốt lõi (TTM)</Text>
            <Text selectable style={[txt.screenVal, { color: colors.ink.primary }]}>
              {formatVndBillionsVi(activeCore.core_operating_profit_ttm, { accountingNegative: true, withUnit: true })}
            </Text>
          </View>
        ) : null}

        <View style={[styles.groupedBox, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md }]}>
          <View style={styles.matrixGrid}>
            {topFourMetrics.map((metric, idx) => {
              const flagMeta = metric.flag && metric.flag !== "VALID" ? getRatioStatusFlagMetaVi(metric.flag) : null;
              return (
                <Pressable
                  key={metric.ratioName}
                  testID={`s11-core-metric-${metric.ratioName}`}
                  onPress={() => openRatio(metric.ratioName, metric.formatted, metric.formatType, metric.periodEndDate)}
                  accessibilityRole="button"
                  accessibilityLabel={`Xem nguồn chỉ số ${metric.label}: ${metric.formatted}`}
                  style={({ pressed }) => [
                    styles.matrixCell,
                    {
                      backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                      borderRightColor: colors.border.default,
                      borderRightWidth: idx % 2 === 0 ? StyleSheet.hairlineWidth : 0,
                      borderBottomColor: colors.border.default,
                      borderBottomWidth: idx < 2 || Boolean(fifthMetric) ? StyleSheet.hairlineWidth : 0,
                      padding: spacing[2],
                    },
                  ]}
                >
                  <View style={styles.tileTopRow}>
                    <Text maxFontSizeMultiplier={1.5} style={[txt.cap, { color: colors.ink.muted, flex: 1 }]}>{metric.label}</Text>
                    <ChevronRightIcon size={13} color={colors.ink.subtle} />
                  </View>
                  <Text selectable style={[txt.monoCell, { color: colors.ink.primary }]}>{metric.formatted}</Text>
                  {flagMeta ? <Text maxFontSizeMultiplier={1.4} style={[txt.cap, { color: colors.risk.mid }]}>{flagMeta.label}</Text> : null}
                </Pressable>
              );
            })}
          </View>

          {fifthMetric ? (
            <Pressable
              testID={`s11-core-metric-${fifthMetric.ratioName}`}
              onPress={() => openRatio(fifthMetric.ratioName, fifthMetric.formatted, fifthMetric.formatType, fifthMetric.periodEndDate)}
              accessibilityRole="button"
              accessibilityLabel={`Xem nguồn chỉ số ${fifthMetric.label}: ${fifthMetric.formatted}`}
              style={({ pressed }) => [
                styles.groupedRow,
                { backgroundColor: pressed ? colors.surface.surfaceHover : "transparent", paddingHorizontal: spacing["2_5"], paddingVertical: spacing[2] },
              ]}
            >
              <Text style={[txt.cap, { color: colors.ink.muted, flex: 1 }]}>{fifthMetric.label}</Text>
              <Text selectable style={[txt.monoCell, { color: colors.ink.primary }]}>{fifthMetric.formatted}</Text>
              <ChevronRightIcon size={13} color={colors.ink.subtle} />
            </Pressable>
          ) : null}
        </View>
      </View>

      {/* 2. Beneish M-8 Hairline Grouped List */}
      <View testID="s11-beneish-card" style={cardSurface}>
        <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
          <Text style={[txt.section, { color: colors.ink.primary, flex: 1 }]}>Beneish M-Score (8 nhân tố)</Text>
          <View style={[styles.statusBadge, { backgroundColor: beneishBadgeColors.bg, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: 3 }]}>
            <Text maxFontSizeMultiplier={1.5} style={[txt.capBold, { color: beneishBadgeColors.fg }]}>{beneishMeta.label}</Text>
          </View>
        </View>

        <View style={[styles.scoreSummaryRow, { gap: spacing[3] }]}>
          <Text selectable style={[txt.kpi, { color: colors.ink.primary }]}>{formatNumberVi(latestMl?.beneish_m8_score, 2)}</Text>
          <Text style={[txt.cap, styles.flexOne, { color: colors.ink.muted }]}>{beneishMeta.description}</Text>
        </View>

        <Text style={[txt.cap, { color: colors.ink.muted }]}>
          Các tỷ số tham chiếu giúp kiểm chứng dữ liệu đầu vào; điểm M-8 tổng hợp được tính trực tiếp tại máy chủ.
        </Text>

        <View style={[styles.groupedBox, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md }]}>
          {BENEISH_COMPONENTS.map((comp, idx) => {
            const proxyVal = comp.proxyRatioName ? readRowNumber(latestRatioRow, comp.proxyRatioName) : null;
            const hasValidAggregateM8 =
              typeof latestMl?.beneish_m8_score === "number" &&
              Number.isFinite(latestMl.beneish_m8_score);
            const rawBeneishFlag = latestMl?.beneish_flag ?? "";

            let fallbackStatusVi = "Thiếu dữ liệu thành phần (chưa đủ 8 chỉ số)";
            if (rawBeneishFlag === "MISSING_DEPRECIATION_DIRECT_CF" && comp.code === "DEPI") {
              fallbackStatusVi = "Lược bỏ (LCTT trực tiếp)";
            } else if (rawBeneishFlag === "MISSING_PRIOR_YEAR_BASE") {
              fallbackStatusVi = "Thiếu kỳ gốc năm trước";
            } else if (rawBeneishFlag === "MIXED_TAXONOMY") {
              fallbackStatusVi = "Ngắt cầu TT200/TT99";
            } else if (!comp.proxyRatioName && hasValidAggregateM8) {
              fallbackStatusVi = "Tính gộp tại máy chủ (M-8)";
            }

            const proxyFormatted =
              proxyVal !== null
                ? comp.formatType === "DAYS"
                  ? `${formatIntegerVi(proxyVal)} ngày`
                  : formatPercentVi(proxyVal, { decimals: 1 })
                : null;
            const rightLabel =
              comp.proxyLabelVi && proxyFormatted !== null
                ? `Tham chiếu ${comp.proxyLabelVi}: ${proxyFormatted}`
                : fallbackStatusVi;
            const rowBorderStyle = {
              borderBottomColor: colors.border.default,
              borderBottomWidth:
                idx === BENEISH_COMPONENTS.length - 1 ? 0 : StyleSheet.hairlineWidth,
              paddingHorizontal: spacing["2_5"],
              paddingVertical: spacing["1_5"],
              gap: spacing[2],
            };

            if (comp.proxyRatioName && comp.formatType && proxyFormatted !== null) {
              return (
                <Pressable
                  key={comp.code}
                  testID={`s11-beneish-proxy-${comp.code}`}
                  onPress={() =>
                    openRatio(
                      comp.proxyRatioName!,
                      proxyFormatted,
                      comp.formatType!,
                      latestRatioDate,
                    )
                  }
                  accessibilityRole="button"
                  accessibilityLabel={`Xem nguồn tỷ số tham chiếu ${comp.labelVi}: ${rightLabel}`}
                  style={({ pressed }) => [
                    styles.groupedRow,
                    rowBorderStyle,
                    { backgroundColor: pressed ? colors.surface.surfaceHover : "transparent" },
                  ]}
                >
                  <Text maxFontSizeMultiplier={1.5} style={[txt.monoCapBold, { color: colors.brand.accentInk, minWidth: 42 }]}>{comp.code}</Text>
                  <Text style={[txt.cap, styles.flexOne, { color: colors.ink.primary }]}>{comp.labelVi}</Text>
                  <Text maxFontSizeMultiplier={1.5} style={[txt.monoCap, { color: colors.ink.primary, fontWeight: "600" }]}>
                    {rightLabel}
                  </Text>
                </Pressable>
              );
            }

            return (
              <View
                key={comp.code}
                style={[styles.groupedRow, rowBorderStyle]}
              >
                <Text maxFontSizeMultiplier={1.5} style={[txt.monoCapBold, { color: colors.brand.accentInk, minWidth: 42 }]}>{comp.code}</Text>
                <Text style={[txt.cap, styles.flexOne, { color: colors.ink.primary }]}>{comp.labelVi}</Text>
                <Text maxFontSizeMultiplier={1.5} style={[txt.cap, { color: colors.ink.subtle }]}>
                  {rightLabel}
                </Text>
              </View>
            );
          })}
        </View>

        {latestMl ? (
          <Pressable
            testID="s11-beneish-source-btn"
            onPress={() => onOpenModelSource("Điểm số Beneish M-Score", "Chỉ báo khả năng điều chỉnh lợi nhuận (M-8)", formatNumberVi(latestMl.beneish_m8_score, 2), latestMl)}
            accessibilityRole="button"
            hitSlop={{ top: 4, bottom: 4 }}
            accessibilityLabel="Kiểm chứng nguồn mô hình Beneish M-Score"
            style={({ pressed }) => [styles.sourceBtn, { backgroundColor: pressed ? colors.surface.surfaceHover : colors.brand.accentSoft, borderRadius: radius.sm, paddingHorizontal: spacing["2_5"], paddingVertical: spacing["1_5"], gap: spacing["1_5"] }]}
          >
            <FileCheckIcon size={14} color={colors.brand.accentInk} />
            <Text maxFontSizeMultiplier={1.6} style={[txt.capSemi, { color: colors.brand.accentInk }]}>Kiểm chứng nguồn mô hình</Text>
          </Pressable>
        ) : null}
      </View>

      {/* 3. Piotroski F-9 ScoreDots & Hairline Grouped Checklist */}
      <View testID="s11-piotroski-card" style={cardSurface}>
        <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
          <View style={styles.flexOne}>
            <Text style={[txt.section, { color: colors.ink.primary }]}>Bảng kiểm Piotroski F-Score (9 tiêu chí)</Text>
            <View style={{ marginTop: 4 }}>
              <ScoreDots testID="s11-piotroski-dots" score={latestMl?.piotroski_f_score} validComponents={latestMl?.piotroski_valid_components_count} naReason={latestMl?.piotroski_na_reason} />
            </View>
          </View>
          <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.brand.accentInk, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700" }]}>
            {latestMl?.piotroski_f_score !== null && latestMl?.piotroski_f_score !== undefined ? `${formatIntegerVi(latestMl.piotroski_f_score)}/9` : "N/A"}
          </Text>
        </View>

        <Text style={[txt.cap, { color: colors.ink.muted }]}>
          {piotroskiNaReason
            ? `${piotroskiNaReason} (${formatIntegerVi(latestMl?.piotroski_valid_components_count ?? 0)}/9 tiêu chí khả dụng)`
            : `Độ phủ dữ liệu: ${formatIntegerVi(latestMl?.piotroski_valid_components_count ?? 0)}/9 tiêu chí đầu vào hợp lệ.`}
        </Text>

        <View style={[styles.groupedBox, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md }]}>
          {PIOTROSKI_CRITERIA_META_VI.map((criterion, idx) => {
            const isMissing = missingPiotroskiSet.has(criterion.code);
            const statusText = !latestMl ? "Chưa có dữ liệu" : isMissing ? "Thiếu dữ liệu" : "Đủ đầu vào";
            const statusColor = !latestMl ? colors.ink.subtle : isMissing ? colors.risk.mid : colors.risk.low;
            return (
              <View
                key={criterion.code}
                testID={`s11-piotroski-row-${criterion.code}`}
                style={[
                  styles.groupedRow,
                  {
                    borderBottomColor: colors.border.default,
                    borderBottomWidth: idx === PIOTROSKI_CRITERIA_META_VI.length - 1 ? 0 : StyleSheet.hairlineWidth,
                    paddingHorizontal: spacing["2_5"],
                    paddingVertical: spacing["1_5"],
                    gap: spacing[2],
                  },
                ]}
              >
                <Text maxFontSizeMultiplier={1.5} style={[txt.monoCapBold, { color: colors.ink.subtle, minWidth: 22 }]}>{`F${idx + 1}`}</Text>
                <Text style={[txt.cap, styles.flexOne, { color: colors.ink.primary }]}>{criterion.labelVi}</Text>
                <Text maxFontSizeMultiplier={1.5} style={[txt.capSemi, { color: statusColor }]}>{statusText}</Text>
              </View>
            );
          })}
        </View>

        {latestMl ? (
          <Pressable
            testID="s11-piotroski-source-btn"
            onPress={() => onOpenModelSource("Điểm số Piotroski F-Score", "Tổng điểm 9 tiêu chí cơ bản", latestMl.piotroski_f_score !== null && latestMl.piotroski_f_score !== undefined ? `${formatIntegerVi(latestMl.piotroski_f_score)}/9` : "N/A", latestMl)}
            accessibilityRole="button"
            hitSlop={{ top: 4, bottom: 4 }}
            accessibilityLabel="Kiểm chứng nguồn mô hình Piotroski F-Score"
            style={({ pressed }) => [styles.sourceBtn, { backgroundColor: pressed ? colors.surface.surfaceHover : colors.brand.accentSoft, borderRadius: radius.sm, paddingHorizontal: spacing["2_5"], paddingVertical: spacing["1_5"], gap: spacing["1_5"] }]}
          >
            <FileCheckIcon size={14} color={colors.brand.accentInk} />
            <Text maxFontSizeMultiplier={1.6} style={[txt.capSemi, { color: colors.brand.accentInk }]}>Kiểm chứng nguồn F-Score</Text>
          </Pressable>
        ) : null}
      </View>

      {/* 4. Accounting Red Flags (X/10) + Collapsible Passed Rules + Expert HITL */}
      <View testID="s11-red-flags-card" style={cardSurface}>
        <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
          <Text style={[txt.section, { color: colors.ink.primary, flex: 1 }]}>Danh sách cờ đỏ kế toán</Text>
          <View testID="s11-red-flags-count" style={[styles.statusBadge, { backgroundColor: dedupedRedFlags.length > 0 ? colors.risk.highSoft : colors.risk.lowSoft, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: 2 }]}>
            <Text maxFontSizeMultiplier={1.5} style={[txt.capBold, TABULAR_NUMS_STYLE, { color: dedupedRedFlags.length > 0 ? colors.risk.high : colors.risk.low }]}>
              {`${formatIntegerVi(dedupedRedFlags.length)}/${formatIntegerVi(totalRuleCount)} cờ đỏ`}
            </Text>
          </View>
        </View>

        {dedupedRedFlags.length === 0 ? (
          <Text style={[txt.body, { color: colors.ink.muted }]}>
            Không ghi nhận cờ đỏ kế toán nào trong kỳ đã chọn.
          </Text>
        ) : (
          <View style={{ gap: spacing[2] }}>
            {dedupedRedFlags.map((flag, idx) => (
              <View key={`${flag.flag_code}-${idx}`} style={{ gap: spacing[1] }}>
                <RedFlagAccordionRow testID={`s08-quality-flag-${idx}`} flag={flag} onInspectSource={onOpenRedFlagSource} />
                {isAuthenticated ? (
                  <Pressable
                    testID={`s11-hitl-feedback-btn-${idx}`}
                    onPress={() => openFeedbackSheet(flag)}
                    hitSlop={{ top: 4, bottom: 4, left: 4, right: 4 }}
                    accessibilityRole="button"
                    accessibilityLabel={`Gửi phản hồi chuyên gia cho ${formatRedFlagCodeLabelVi(flag.flag_code)}`}
                    style={({ pressed }) => [styles.hitlInlineBtn, { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: 5 }]}
                  >
                    <Text maxFontSizeMultiplier={1.5} style={[txt.capSemi, { color: colors.brand.accentInk }]}>Phản hồi chuyên gia</Text>
                  </Pressable>
                ) : null}
              </View>
            ))}
          </View>
        )}

        {passedRules.length > 0 ? (
          <View style={[styles.passedWrap, { borderTopColor: colors.border.default, paddingTop: spacing[2], gap: spacing["1_5"] }]}>
            <Pressable
              testID="s11-passed-rules-toggle"
              onPress={() => setShowPassedRules((prev) => !prev)}
              accessibilityRole="button"
              accessibilityState={{ expanded: showPassedRules }}
              accessibilityLabel={`Các quy tắc đạt chuẩn (${passedRules.length}/${totalRuleCount})`}
              style={({ pressed }) => [styles.passedToggleRow, { backgroundColor: pressed ? colors.surface.surfaceHover : "transparent", borderRadius: radius.sm, paddingVertical: 4 }]}
            >
              <CheckCircleIcon size={15} color={colors.risk.low} />
              <Text style={[txt.capSemi, { color: colors.ink.primary, flex: 1 }]}>
                {`Các quy tắc đạt chuẩn (${formatIntegerVi(passedRules.length)}/${formatIntegerVi(totalRuleCount)})`}
              </Text>
              <ChevronDownIcon size={14} color={colors.ink.subtle} />
            </Pressable>

            {showPassedRules ? (
              <View testID="s11-passed-rules-list" style={[styles.groupedBox, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md }]}>
                {passedRules.map((rule, idx) => (
                  <View
                    key={rule.flag_code}
                    style={[
                      styles.passedItemRow,
                      {
                        borderBottomColor: colors.border.default,
                        borderBottomWidth: idx === passedRules.length - 1 ? 0 : StyleSheet.hairlineWidth,
                        paddingHorizontal: spacing["2_5"],
                        paddingVertical: spacing[2],
                      },
                    ]}
                  >
                    <CheckCircleIcon size={14} color={colors.risk.low} />
                    <View style={styles.flexOne}>
                      <Text style={[txt.capSemi, { color: colors.ink.primary }]}>
                        {`${formatRedFlagCodeLabelVi(rule.flag_code)} · ${sanitizeTextVi(rule.title_vn, "Quy tắc đạt chuẩn")}`}
                      </Text>
                      <Text style={[txt.cap, { color: colors.ink.muted, marginTop: 2 }]}>
                        {sanitizeTextVi(rule.description_vn, "")}
                      </Text>
                    </View>
                  </View>
                ))}
              </View>
            ) : null}
          </View>
        ) : null}
      </View>

      {/* Expert HITL Feedback Sheet */}
      <ContinuitySheet
        sheetRef={hitlSheetRef}
        snapPoints={HITL_SHEET_SNAPS}
        initialSnapIndex={0}
        title="Phản hồi chuyên gia"
        subtitle={feedbackFlag ? `${ticker} · ${formatRedFlagCodeLabelVi(feedbackFlag.flag_code)} · ${formatDateVi(feedbackFlag.period_end_date)}` : undefined}
        onDismiss={() => setFeedbackFlag(null)}
        testID={feedbackFlag ? "s11-hitl-sheet" : undefined}
      >
        {feedbackFlag ? (
          <ContinuitySheetScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ paddingHorizontal: spacing[4], paddingVertical: spacing[3], gap: spacing[3] }}>
            <View style={{ gap: spacing["1_5"] }}>
              <Text style={[txt.label, { color: colors.ink.primary }]}>Kết luận chuyên gia</Text>
              <View style={[styles.verdictRow, { gap: spacing[2] }]}>
                {(
                  [
                    { key: "BENIGN_DOMAIN_EXCEPTION", label: "Ngoại lệ ngành lành tính" },
                    { key: "CONFIRMED_RISK", label: "Xác nhận rủi ro thực sự" },
                  ] as const
                ).map((opt) => {
                  const selected = verdict === opt.key;
                  return (
                    <Pressable
                      key={opt.key}
                      testID={`s11-hitl-verdict-${opt.key}`}
                      onPress={() => setVerdict(opt.key)}
                      accessibilityRole="radio"
                      accessibilityLabel={opt.label}
                      accessibilityState={{ selected }}
                      style={[styles.verdictBtn, { backgroundColor: selected ? colors.brand.accentSoft : colors.surface.surfaceMuted, borderColor: selected ? colors.brand.accentInk : colors.border.default, borderRadius: radius.md, padding: spacing[2] }]}
                    >
                      <Text style={[txt.capSemi, { color: selected ? colors.brand.accentInk : colors.ink.primary, textAlign: "center" }]}>{opt.label}</Text>
                    </Pressable>
                  );
                })}
              </View>
            </View>

            <View style={{ gap: spacing["1_5"] }}>
              <Text style={[txt.label, { color: colors.ink.primary }]}>Nhóm nguyên nhân nghiệp vụ</Text>
              <View style={[styles.reasonChipsWrap, { gap: spacing["1_5"] }]}>
                {HITL_REASON_OPTIONS.map((opt) => {
                  const selected = reasonCategory === opt.value;
                  return (
                    <Pressable
                      key={opt.value}
                      testID={`s11-hitl-reason-${opt.value}`}
                      onPress={() => setReasonCategory(opt.value)}
                      accessibilityRole="button"
                      accessibilityLabel={opt.label}
                      accessibilityState={{ selected }}
                      style={[styles.reasonChip, { backgroundColor: selected ? colors.brand.accentSoft : colors.surface.surfaceMuted, borderColor: selected ? colors.brand.accentInk : colors.border.default, borderRadius: radius.pill, paddingHorizontal: spacing["2_5"], paddingVertical: 5 }]}
                    >
                      <Text style={[txt.capSemi, { color: selected ? colors.brand.accentInk : colors.ink.muted }]}>{opt.label}</Text>
                    </Pressable>
                  );
                })}
              </View>
            </View>

            <View style={{ gap: spacing[1] }}>
              <Text style={[txt.label, { color: colors.ink.primary }]}>Trang thuyết minh tham chiếu (tùy chọn)</Text>
              <ContinuitySheetTextInput
                testID="s11-hitl-citation-input"
                value={citationPage}
                onChangeText={setCitationPage}
                keyboardType="number-pad"
                placeholder="Ví dụ: 24"
                placeholderTextColor={colors.ink.subtle}
                style={[styles.sheetInput, txt.body, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, color: colors.ink.primary, paddingHorizontal: spacing["2_5"], paddingVertical: spacing[2] }]}
              />
            </View>

            <View style={{ gap: spacing[1] }}>
              <Text style={[txt.label, { color: colors.ink.primary }]}>Lập luận chuyên môn / bằng chứng BCTC</Text>
              <ContinuitySheetTextInput
                testID="s11-hitl-note-input"
                value={note}
                onChangeText={setNote}
                multiline
                numberOfLines={3}
                placeholder="Nêu rõ khoản mục thuyết minh hoặc lý do nghiệp vụ..."
                placeholderTextColor={colors.ink.subtle}
                style={[styles.sheetTextarea, txt.body, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, color: colors.ink.primary, paddingHorizontal: spacing["2_5"], paddingVertical: spacing[2] }]}
              />
            </View>

            {formError ? <Text testID="s11-hitl-error" style={[txt.capSemi, { color: colors.risk.high }]}>{formError}</Text> : null}

            <Text style={[txt.cap, { color: colors.ink.subtle, lineHeight: typography.scale.caption.lineHeight }]}>
              Lưu ý quản trị mô hình: Phản hồi được lưu tách biệt để Bộ phận Kiểm định (Ops) đánh giá ngoại lệ theo ngành, không ghi đè nhãn huấn luyện ML.
            </Text>

            <Button testID="s11-hitl-submit-btn" title="Lưu phản hồi" loading={submitHitlMutation.isPending} onPress={() => { void handleSubmitHitl(); }} />
          </ContinuitySheetScrollView>
        ) : null}
      </ContinuitySheet>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  sectionHeaderRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" },
  headlineStrip: { borderTopWidth: StyleSheet.hairlineWidth, gap: 2 },
  groupedBox: { borderCurve: "continuous", overflow: "hidden" },
  matrixGrid: { flexDirection: "row", flexWrap: "wrap" },
  matrixCell: { width: "50%", gap: 3 },
  tileTopRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 4 },
  groupedRow: { flexDirection: "row", alignItems: "center", gap: 8 },
  statusBadge: { borderCurve: "continuous" },
  scoreSummaryRow: { flexDirection: "row", alignItems: "center", flexWrap: "wrap" },
  sourceBtn: { flexDirection: "row", alignItems: "center", alignSelf: "flex-start", minHeight: 36, borderCurve: "continuous" },
  hitlInlineBtn: { alignSelf: "flex-end", borderWidth: 1, borderCurve: "continuous" },
  passedWrap: { borderTopWidth: StyleSheet.hairlineWidth },
  passedToggleRow: { flexDirection: "row", alignItems: "center", gap: 6 },
  passedItemRow: { flexDirection: "row", alignItems: "flex-start", gap: 8 },
  verdictRow: { flexDirection: "row" },
  verdictBtn: { flex: 1, borderWidth: 1, borderCurve: "continuous", alignItems: "center", justifyContent: "center" },
  reasonChipsWrap: { flexDirection: "row", flexWrap: "wrap" },
  reasonChip: { borderWidth: 1, borderCurve: "continuous" },
  sheetInput: { borderWidth: 1, borderCurve: "continuous", minHeight: 40 },
  sheetTextarea: { borderWidth: 1, borderCurve: "continuous", minHeight: 78, textAlignVertical: "top" },
});
