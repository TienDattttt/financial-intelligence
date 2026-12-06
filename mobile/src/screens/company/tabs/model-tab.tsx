import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type {
  AnomalyDriverItem,
  AnomalyDriversResponse,
  CompanyMarketOverlayResponse,
  MLScoreItem,
  SourceDrawerRequest,
} from "@/api/queries/company";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  formatMertonDtdFlagLabelVi,
  formatModelRoleLabelVi,
  getCatalogRatioLabelVi,
  isCatalogRatioName,
} from "@/compliance/ratio-lineage-catalog";
import {
  ChevronRightIcon,
  EmptyState,
  ErrorRetry,
  FileCheckIcon,
  RiskTierBadge,
  SkeletonShimmer,
} from "@/components";
import { MlHistorySvg } from "@/components/charts/ml-history-svg";
import {
  ShapWaterfallSvg,
  buildShapWaterfallDrivers,
} from "@/components/charts/shap-waterfall-svg";
import type { PeriodType } from "@/context/global-context";
import {
  parseShapExplanation,
  resolveMlFeatureFormatType,
  selectMertonOverlayPoint,
} from "@/screens/company/company-dossier-utils";
import { useTheme } from "@/theme/theme-context";
import {
  MINUS_SIGN,
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatIntegerVi,
  formatNumberVi,
  formatPercentVi,
  formatPeriodLabelVi,
  formatRatioByTypeVi,
} from "@/utils/format-vn";
import { buildShapNarrativeVi } from "@/utils/shap-narrative";

export interface ModelTabProps {
  readonly ticker: string;
  readonly periodType: PeriodType;
  readonly mlScores?: readonly MLScoreItem[];
  readonly latestMl: MLScoreItem | null;
  readonly anomalyDrivers?: AnomalyDriversResponse;
  readonly anomalyDriversLoading?: boolean;
  readonly anomalyDriversError?: boolean;
  readonly anomalyDriversErrorMessage?: string;
  readonly onRetryAnomalyDrivers?: () => void;
  readonly marketOverlay?: CompanyMarketOverlayResponse;
  readonly marketOverlayLoading?: boolean;
  readonly marketOverlayError?: boolean;
  readonly marketOverlayErrorMessage?: string;
  readonly onRetryMarketOverlay?: () => void;
  readonly onOpenModelSource: (
    title: string,
    primaryLabel: string,
    primaryValue: string,
    ml: MLScoreItem,
  ) => void;
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
}

const DIRECTION_LABELS_VI: Record<AnomalyDriverItem["direction_vs_sector"], string> = {
  ABOVE_MEDIAN: "Cao hơn TV ngành",
  BELOW_MEDIAN: "Thấp hơn TV ngành",
  AT_MEDIAN: "Tương đương TV ngành",
};

function formatSignedZ(value: number): string {
  if (!Number.isFinite(value)) return "—";
  const abs = Math.abs(value);
  if (abs < 0.005) return "0,00 σ";
  const formatted = formatNumberVi(abs, 2);
  return value >= 0 ? `+${formatted} σ` : `${MINUS_SIGN}${formatted} σ`;
}

export function ModelTab({
  ticker,
  periodType,
  mlScores,
  latestMl,
  anomalyDrivers,
  anomalyDriversLoading = false,
  anomalyDriversError = false,
  anomalyDriversErrorMessage,
  onRetryAnomalyDrivers,
  marketOverlay,
  marketOverlayLoading = false,
  marketOverlayError = false,
  marketOverlayErrorMessage,
  onRetryMarketOverlay,
  onOpenModelSource,
  onOpenSource,
}: ModelTabProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [selectedPeriodEnd, setSelectedPeriodEnd] = useState<string | null>(null);

  const txt = useMemo(
    () => ({
      section: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "600" as const },
      bodySemi: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, fontWeight: "600" as const },
      cap: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize },
      capSemi: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" as const },
      capBold: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" as const },
      monoCap: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" as const },
      monoCell: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoCell.fontSize, fontWeight: "700" as const },
      monoKpi: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoKpi.fontSize, fontWeight: "700" as const },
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

  const effectiveMlScores = useMemo<readonly MLScoreItem[]>(
    () => (mlScores && mlScores.length > 0 ? mlScores : latestMl ? [latestMl] : []),
    [latestMl, mlScores],
  );

  const activeMl = useMemo<MLScoreItem | null>(() => {
    if (selectedPeriodEnd) {
      const match = effectiveMlScores.find((item) => item.period_end_date === selectedPeriodEnd);
      if (match) return match;
    }
    if (latestMl) return latestMl;
    if (effectiveMlScores.length === 0) return null;
    return [...effectiveMlScores].sort((a, b) => b.period_end_date.localeCompare(a.period_end_date))[0] ?? null;
  }, [effectiveMlScores, latestMl, selectedPeriodEnd]);

  const defaultLatestDate = useMemo(() => {
    if (latestMl) return latestMl.period_end_date;
    if (effectiveMlScores.length === 0) return null;
    return [...effectiveMlScores].sort((a, b) => b.period_end_date.localeCompare(a.period_end_date))[0]?.period_end_date ?? null;
  }, [effectiveMlScores, latestMl]);

  const isCustomPeriod = Boolean(
    selectedPeriodEnd && activeMl && defaultLatestDate && activeMl.period_end_date !== defaultLatestDate,
  );

  const shap = useMemo(() => parseShapExplanation(activeMl), [activeMl]);
  const shapNarrative = useMemo(() => buildShapNarrativeVi(shap), [shap]);

  const shapDrivers = useMemo(() => {
    const raw = buildShapWaterfallDrivers(shap, 4);
    return raw.map((driver) => ({
      ...driver,
      onPress: activeMl
        ? () => {
            if (driver.feature && isCatalogRatioName(driver.feature)) {
              onOpenSource({
                kind: "ratio",
                ratioName: driver.feature,
                ticker,
                periodEndDate: activeMl.period_end_date,
                labelVi: getCatalogRatioLabelVi(driver.feature),
                displayValue: driver.valueText,
                formatType: resolveMlFeatureFormatType(driver.feature),
              });
              return;
            }
            onOpenModelSource(
              driver.label,
              "Đóng góp SHAP (Log-odds)",
              `${driver.delta >= 0 ? "+" : MINUS_SIGN}${formatNumberVi(Math.abs(driver.delta), 3)}`,
              activeMl,
            );
          }
        : undefined,
    }));
  }, [activeMl, onOpenModelSource, onOpenSource, shap, ticker]);

  const mertonPoint = useMemo(() => selectMertonOverlayPoint(marketOverlay), [marketOverlay]);
  const mertonDtd = typeof mertonPoint?.merton_dtd === "number" && Number.isFinite(mertonPoint.merton_dtd) ? mertonPoint.merton_dtd : null;
  const naiveEdf = typeof mertonPoint?.naive_edf === "number" && Number.isFinite(mertonPoint.naive_edf) ? mertonPoint.naive_edf : null;
  const equityVol1Y = typeof mertonPoint?.equity_volatility_1y === "number" && Number.isFinite(mertonPoint.equity_volatility_1y) ? mertonPoint.equity_volatility_1y : null;
  const mertonTradeDate = mertonPoint?.trade_date ?? marketOverlay?.as_of ?? null;
  const dtdFlagLabel = formatMertonDtdFlagLabelVi(mertonPoint?.dtd_flag);

  const mertonBadge = useMemo(() => {
    if (mertonDtd === null) {
      return { label: mertonPoint?.dtd_flag ? dtdFlagLabel : "Chưa có dữ liệu", bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
    }
    if (mertonDtd < 1.5) return { label: `${formatNumberVi(mertonDtd, 2)} σ · Cảnh báo`, bg: colors.risk.highSoft, fg: colors.risk.high };
    if (mertonDtd < 2.5) return { label: `${formatNumberVi(mertonDtd, 2)} σ · Theo dõi`, bg: colors.risk.midSoft, fg: colors.risk.mid };
    return { label: `${formatNumberVi(mertonDtd, 2)} σ · Vùng đệm tốt`, bg: colors.risk.lowSoft, fg: colors.risk.low };
  }, [colors, dtdFlagLabel, mertonDtd, mertonPoint?.dtd_flag]);

  const isOutlier = Boolean(anomalyDrivers?.statistical_outlier_flag || anomalyDrivers?.is_multivariate_outlier);
  const anomalyBadge = isOutlier
    ? { label: "Bất thường thống kê", bg: colors.risk.highSoft, fg: colors.risk.high }
    : { label: "Phân bố bình thường", bg: colors.risk.lowSoft, fg: colors.risk.low };

  const handleInspectMerton = () => {
    onOpenSource({
      kind: "model",
      title: "Đối chứng Thị trường · Merton DTD",
      ticker,
      provenance: {
        primaryLabel: "Khoảng cách vỡ nợ (Merton DTD)",
        primaryValue: mertonDtd !== null ? `${formatNumberVi(mertonDtd, 2)} σ` : dtdFlagLabel,
        statusLabel: dtdFlagLabel,
        statusTone: mertonDtd === null ? "neutral" : mertonDtd < 1.5 ? "high" : mertonDtd < 2.5 ? "mid" : "low",
        periodEndDate: mertonTradeDate,
        modelVersion: activeMl?.model_version ?? "merton_dtd_v2",
        modelRole: "SCREENING_INDICATOR",
        explanationVi: "Mô hình Merton Distance-to-Default kết hợp vốn hóa EOD, biến động cổ phiếu 1 năm và điểm vỡ nợ từ nợ vay BCTC.",
        evidenceItems: [
          { label: "Xác suất EDF 1 năm", value: formatPercentVi(naiveEdf, { decimals: 2 }), mono: true },
          { label: "Biến động giá 1 năm", value: formatPercentVi(equityVol1Y, { decimals: 1 }), mono: true },
          { label: "Trạng thái dữ liệu", value: dtdFlagLabel },
        ],
      },
    });
  };

  const handleInspectAnomalyDriver = (drv: AnomalyDriverItem) => {
    const fmt = resolveMlFeatureFormatType(drv.metric_name);
    if (isCatalogRatioName(drv.metric_name)) {
      onOpenSource({
        kind: "ratio",
        ratioName: drv.metric_name,
        ticker,
        periodEndDate: anomalyDrivers?.period_end_date,
        labelVi: getCatalogRatioLabelVi(drv.metric_name),
        displayValue: formatRatioByTypeVi(drv.company_value, fmt),
        formatType: fmt,
      });
      return;
    }
    onOpenSource({
      kind: "model",
      title: sanitizeTextVi(drv.display_name_vn, "Yếu tố bất thường thống kê"),
      ticker,
      provenance: {
        primaryLabel: "Độ lệch chuẩn so với ngành (Z-Score)",
        primaryValue: formatSignedZ(drv.sector_z),
        statusLabel: DIRECTION_LABELS_VI[drv.direction_vs_sector] ?? "So với ngành",
        statusTone: Math.abs(drv.sector_z) >= 2 ? "high" : "mid",
        periodEndDate: anomalyDrivers?.period_end_date ?? activeMl?.period_end_date,
        periodType: anomalyDrivers?.period_type ?? periodType,
        statementScope: anomalyDrivers?.statement_scope,
        modelVersion: activeMl?.model_version ?? "isolation_forest_v2",
        modelRole: "SCREENING_INDICATOR",
        explanationVi: "Chỉ tiêu được trích xuất từ mô hình phát hiện bất thường đa biến (Isolation Forest + Z-Score nội ngành).",
        evidenceItems: [
          { label: "Giá trị doanh nghiệp", value: formatRatioByTypeVi(drv.company_value, fmt), mono: true },
          { label: "Trung vị ngành", value: formatRatioByTypeVi(drv.peer_median, fmt), mono: true },
          { label: "Số doanh nghiệp đối chiếu", value: `${formatIntegerVi(drv.peer_count)} DN`, mono: true },
        ],
      },
    });
  };

  const activePeriodLabel = activeMl ? formatPeriodLabelVi(activeMl.period_end_date, activeMl.period_type ?? periodType) : null;

  return (
    <View testID="s08-model-summary-panel" style={{ gap: spacing[3] }}>
      {/* 0. Historical ML Risk Trajectory */}
      {effectiveMlScores.length > 0 ? (
        <View testID="s12-ml-history-card" style={cardSurface}>
          <Text style={[txt.section, { color: colors.ink.primary }]}>Diễn biến lịch sử điểm rủi ro mô hình</Text>
          <MlHistorySvg
            testID="s12-ml-history"
            mlScores={effectiveMlScores}
            periodType={periodType}
            selectedPeriodEnd={activeMl?.period_end_date ?? null}
            onSelectPeriod={(ped) => setSelectedPeriodEnd(ped === defaultLatestDate ? null : ped)}
          />
          {isCustomPeriod && activePeriodLabel ? (
            <Pressable
              testID="s12-reset-period-btn"
              onPress={() => setSelectedPeriodEnd(null)}
              accessibilityRole="button"
              accessibilityLabel={`Đang xem ${activePeriodLabel}, nhấn để quay về kỳ mới nhất`}
              style={({ pressed }) => [
                styles.resetPill,
                { backgroundColor: pressed ? colors.surface.surfaceHover : colors.brand.accentSoft, borderColor: colors.brand.accentInk, borderRadius: radius.pill, paddingHorizontal: spacing[3], paddingVertical: 5 },
              ]}
            >
              <Text maxFontSizeMultiplier={1.4} style={[txt.capBold, { color: colors.brand.accentInk }]}>
                {`Đang xem ${activePeriodLabel} · Về kỳ mới nhất`}
              </Text>
            </Pressable>
          ) : null}
        </View>
      ) : null}

      {/* 1. SHAP Waterfall + Vietnamese Narrative */}
      <View testID="s12-shap-card" style={[...cardSurface, { gap: spacing["2_5"] }]}>
        <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
          <View style={styles.flexOne}>
            <Text style={[txt.section, { color: colors.ink.primary }]}>Giải trình SHAP (Đóng góp vào 1Y PD)</Text>
            <Text style={[txt.cap, { color: colors.ink.muted }]}>
              {activePeriodLabel ? `Kỳ ${activePeriodLabel} · Chạm thanh để xem nguồn` : "Phân rã nhân tố tăng và giảm xác suất kiệt quệ"}
            </Text>
          </View>
          {activeMl ? <RiskTierBadge tier={activeMl.risk_tier} compact /> : null}
        </View>

        <ShapWaterfallSvg
          testID="s12-shap-waterfall"
          drivers={shapDrivers}
          baseValue={shap?.base_value}
          predictionScore={shap?.prediction_score}
          otherFeaturesDelta={shap?.other_features_delta}
        />

        {shapNarrative.length > 0 ? (
          <View testID="s12-shap-narrative" style={[styles.narrativeBox, { borderTopColor: colors.border.default, paddingTop: spacing[2], gap: spacing["1_5"] }]}>
            <Text style={[txt.capBold, { color: colors.ink.primary }]}>Nhận định định lượng từ mô hình (TreeSHAP)</Text>
            {shapNarrative.map((sentence, idx) => (
              <View key={`narr-${idx}`} style={styles.bulletRow}>
                <View style={[styles.bulletDot, { backgroundColor: colors.brand.accentInk, borderRadius: radius.pill }]} />
                <Text selectable style={[txt.cap, styles.flexOne, { color: colors.ink.muted, lineHeight: typography.scale.caption.lineHeight }]}>
                  {sentence}
                </Text>
              </View>
            ))}
          </View>
        ) : null}
      </View>

      {/* 2. Merton Distance-to-Default */}
      {marketOverlayLoading && !marketOverlay ? (
        <SkeletonShimmer height={132} testID="s12-merton-skeleton" />
      ) : marketOverlayError && !marketOverlay ? (
        <ErrorRetry testID="s12-merton-error" title="Không thể tải dữ liệu Merton DTD" message={marketOverlayErrorMessage ?? "Vui lòng thử lại."} onRetry={onRetryMarketOverlay} />
      ) : (
        <View testID="s12-merton-card" style={cardSurface}>
          <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
            <Text style={[txt.section, { color: colors.ink.primary, flex: 1 }]}>Đối chứng Thị trường · Merton DTD</Text>
            <View style={[styles.statusPill, { backgroundColor: mertonBadge.bg, borderRadius: radius.sm }]}>
              <Text maxFontSizeMultiplier={1.4} style={[txt.capBold, TABULAR_NUMS_STYLE, { color: mertonBadge.fg }]}>{mertonBadge.label}</Text>
            </View>
          </View>

          <View style={[styles.groupedBox, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md }]}>
            <View style={styles.splitTwoCol}>
              <View style={[styles.splitCell, { borderRightColor: colors.border.default, borderRightWidth: StyleSheet.hairlineWidth, padding: spacing["2_5"] }]}>
                <Text style={[txt.cap, { color: colors.ink.muted }]}>Khoảng cách vỡ nợ (DTD)</Text>
                <Text selectable style={[txt.monoKpi, { color: colors.ink.primary, marginTop: 2 }]}>
                  {mertonDtd !== null ? `${formatNumberVi(mertonDtd, 2)} σ` : "—"}
                </Text>
                <Text numberOfLines={2} style={[txt.cap, { color: colors.ink.subtle, marginTop: 2 }]}>{dtdFlagLabel}</Text>
              </View>
              <View style={[styles.splitCell, { padding: spacing["2_5"] }]}>
                <Text style={[txt.cap, { color: colors.ink.muted }]}>EDF 1 năm (Thị trường)</Text>
                <Text selectable style={[txt.monoKpi, { color: colors.ink.primary, marginTop: 2 }]}>
                  {formatPercentVi(naiveEdf, { decimals: 2 })}
                </Text>
                <Text numberOfLines={2} style={[txt.cap, TABULAR_NUMS_STYLE, { color: colors.ink.subtle, marginTop: 2 }]}>
                  {`Biến động 1Y: ${formatPercentVi(equityVol1Y, { decimals: 1 })}`}
                </Text>
              </View>
            </View>
          </View>

          <View style={[styles.footerMetaRow, { gap: spacing[2] }]}>
            <Text style={[txt.cap, styles.flexOne, { color: colors.ink.subtle }]}>
              {mertonTradeDate ? `Dữ liệu thị trường EOD đến ${formatDateVi(mertonTradeDate)}` : "Kết hợp giá cổ phiếu EOD và cấu trúc nợ ngắn/dài hạn."}
            </Text>
            <Pressable
              testID="s12-merton-source-btn"
              onPress={handleInspectMerton}
              hitSlop={{ top: 6, bottom: 6, left: 4, right: 4 }}
              accessibilityRole="button"
              accessibilityLabel="Kiểm chứng nguồn mô hình Merton"
              style={({ pressed }) => [styles.inlineAction, { backgroundColor: pressed ? colors.surface.surfaceHover : colors.brand.accentSoft, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: 4, gap: 4 }]}
            >
              <FileCheckIcon size={13} color={colors.brand.accentInk} />
              <Text style={[txt.capSemi, { color: colors.brand.accentInk }]}>Nguồn Merton</Text>
            </Pressable>
          </View>
        </View>
      )}

      {/* 3. Multivariate Anomaly Drivers */}
      {anomalyDriversLoading && !anomalyDrivers ? (
        <SkeletonShimmer height={132} testID="s12-anomaly-skeleton" />
      ) : anomalyDriversError && !anomalyDrivers ? (
        <ErrorRetry testID="s12-anomaly-error" title="Không thể tải nhân tố bất thường thống kê" message={anomalyDriversErrorMessage ?? "Vui lòng thử lại."} onRetry={onRetryAnomalyDrivers} />
      ) : (
        <View testID="s12-anomaly-card" style={cardSurface}>
          <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
            <Text style={[txt.section, { color: colors.ink.primary, flex: 1 }]}>Bất thường đa biến &amp; Lệch chuẩn ngành</Text>
            <View style={[styles.statusPill, { backgroundColor: anomalyBadge.bg, borderRadius: radius.sm }]}>
              <Text maxFontSizeMultiplier={1.4} style={[txt.capBold, { color: anomalyBadge.fg }]}>{anomalyBadge.label}</Text>
            </View>
          </View>

          <Text style={[txt.cap, TABULAR_NUMS_STYLE, { color: colors.ink.muted }]}>
            {`Phân vị bất thường đa biến: ${formatPercentVi(anomalyDrivers?.anomaly_percentile_rank ?? activeMl?.anomaly_percentile_rank, { alreadyPercent: true, decimals: 1 })}`}
          </Text>

          {!anomalyDrivers || anomalyDrivers.drivers.length === 0 ? (
            <Text style={[txt.cap, { color: colors.ink.subtle }]}>
              Chưa ghi nhận chỉ tiêu lệch chuẩn đáng kể so với trung vị ngành cho lát cắt này.
            </Text>
          ) : (
            <View style={[styles.groupedBox, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md }]}>
              {anomalyDrivers.drivers.map((drv, idx) => {
                const fmt = resolveMlFeatureFormatType(drv.metric_name);
                const zColor = Math.abs(drv.sector_z) >= 2 ? colors.risk.high : colors.risk.mid;
                return (
                  <Pressable
                    key={`${drv.metric_name}-${idx}`}
                    testID={`s12-anomaly-driver-${idx}`}
                    onPress={() => handleInspectAnomalyDriver(drv)}
                    accessibilityRole="button"
                    accessibilityLabel={`Nhân tố bất thường: ${sanitizeTextVi(drv.display_name_vn, "Chỉ tiêu đặc trưng")}`}
                    style={({ pressed }) => [
                      styles.groupedListRow,
                      {
                        backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                        borderBottomColor: colors.border.default,
                        borderBottomWidth: idx === anomalyDrivers.drivers.length - 1 ? 0 : StyleSheet.hairlineWidth,
                        paddingHorizontal: spacing["2_5"],
                        paddingVertical: spacing[2],
                        gap: spacing[2],
                      },
                    ]}
                  >
                    <View style={styles.flexOne}>
                      <Text style={[txt.bodySemi, { color: colors.ink.primary }]}>{sanitizeTextVi(drv.display_name_vn, "Chỉ tiêu đặc trưng")}</Text>
                      <Text style={[txt.cap, TABULAR_NUMS_STYLE, { color: colors.ink.muted, marginTop: 2 }]}>
                        {`DN: ${formatRatioByTypeVi(drv.company_value, fmt)} · TV ngành: ${formatRatioByTypeVi(drv.peer_median, fmt)} (${formatIntegerVi(drv.peer_count)} DN)`}
                      </Text>
                    </View>
                    <View style={styles.zScoreCol}>
                      <Text style={[txt.monoCell, { color: zColor }]}>{formatSignedZ(drv.sector_z)}</Text>
                      <ChevronRightIcon size={14} color={colors.ink.subtle} />
                    </View>
                  </Pressable>
                );
              })}
            </View>
          )}
        </View>
      )}

      {/* 4. Quantitative Governance */}
      {!activeMl ? (
        <EmptyState title="Chưa có kết quả mô hình định lượng" description="Doanh nghiệp chưa có đủ chuỗi kỳ công bố hợp lệ để đánh giá mô hình cho lát cắt này." />
      ) : (
        <View testID="s12-governance-card" style={cardSurface}>
          <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
            <Text style={[txt.section, { color: colors.ink.primary, flex: 1 }]}>Quản trị mô hình &amp; Phân cụm đặc trưng</Text>
            {activePeriodLabel ? <Text style={[txt.capSemi, { color: colors.ink.muted }]}>{activePeriodLabel}</Text> : null}
          </View>

          <View style={{ gap: 6 }}>
            <View style={[styles.kvRow, { borderBottomColor: colors.border.default }]}>
              <Text style={[txt.cap, { color: colors.ink.muted }]}>Phiên bản mô hình</Text>
              <Text selectable style={[txt.monoCap, { color: colors.ink.primary }]}>{activeMl.model_version ?? "mới nhất"}</Text>
            </View>
            <View style={[styles.kvRow, { borderBottomColor: colors.border.default }]}>
              <Text style={[txt.cap, { color: colors.ink.muted }]}>Vai trò mô hình</Text>
              <Text style={[txt.capSemi, { color: colors.ink.primary, flexShrink: 1, textAlign: "right" }]}>{formatModelRoleLabelVi(activeMl.model_role)}</Text>
            </View>
            <View style={[styles.kvRow, { borderBottomWidth: 0 }]}>
              <Text style={[txt.cap, { color: colors.ink.muted }]}>Nhóm cấu trúc tài chính</Text>
              <Text style={[txt.capSemi, { color: colors.ink.primary, flexShrink: 1, textAlign: "right" }]}>{sanitizeTextVi(activeMl.cluster_archetype_name, "Chưa phân cụm")}</Text>
            </View>
          </View>

          <Pressable
            testID="s08-model-inspect-btn"
            onPress={() => onOpenModelSource("Xác suất kiệt quệ 1 năm (1Y PD)", "Mô hình hiệu chỉnh toàn chu kỳ", formatPercentVi(activeMl.calibrated_distress_prob, { decimals: 1 }), activeMl)}
            accessibilityRole="button"
            accessibilityLabel="Kiểm chứng nguồn mô hình định lượng 1Y PD"
            style={({ pressed }) => [styles.inspectBtn, { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted, borderRadius: radius.md, padding: spacing["2_5"], gap: spacing[2] }]}
          >
            <View style={styles.flexOne}>
              <Text style={[txt.bodySemi, { color: colors.ink.primary }]}>Kiểm chứng nguồn dữ liệu mô hình</Text>
              <Text style={[txt.cap, TABULAR_NUMS_STYLE, { color: colors.ink.muted }]}>
                {`1Y PD: ${formatPercentVi(activeMl.calibrated_distress_prob, { decimals: 1 })} · Z″: ${formatNumberVi(activeMl.altman_z_double_prime, 2)} · F-Score: ${formatIntegerVi(activeMl.piotroski_f_score)}/9`}
              </Text>
            </View>
            <ChevronRightIcon size={15} color={colors.ink.subtle} />
          </Pressable>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  sectionHeaderRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" },
  resetPill: { alignSelf: "flex-start", borderWidth: 1, borderCurve: "continuous" },
  narrativeBox: { borderTopWidth: StyleSheet.hairlineWidth },
  bulletRow: { flexDirection: "row", alignItems: "flex-start", gap: 8 },
  bulletDot: { width: 5, height: 5, marginTop: 5 },
  statusPill: { paddingHorizontal: 8, paddingVertical: 3, borderCurve: "continuous" },
  groupedBox: { borderCurve: "continuous", overflow: "hidden" },
  splitTwoCol: { flexDirection: "row" },
  splitCell: { flex: 1, minWidth: 0 },
  footerMetaRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" },
  inlineAction: { flexDirection: "row", alignItems: "center", minHeight: 32, borderCurve: "continuous" },
  groupedListRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  zScoreCol: { flexDirection: "row", alignItems: "center", gap: 4 },
  kvRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8, paddingBottom: 6, borderBottomWidth: StyleSheet.hairlineWidth },
  inspectBtn: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", borderCurve: "continuous" },
});
