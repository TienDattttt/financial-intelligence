import React, { useMemo } from "react";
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

export interface ModelTabProps {
  readonly ticker: string;
  readonly periodType: PeriodType;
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

  const shap = useMemo(() => parseShapExplanation(latestMl), [latestMl]);
  const shapDrivers = useMemo(() => {
    const raw = buildShapWaterfallDrivers(shap, 4);
    return raw.map((driver) => ({
      ...driver,
      onPress: latestMl
        ? () => {
            if (driver.feature && isCatalogRatioName(driver.feature)) {
              onOpenSource({
                kind: "ratio",
                ratioName: driver.feature,
                ticker,
                periodEndDate: latestMl.period_end_date,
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
              latestMl,
            );
          }
        : undefined,
    }));
  }, [latestMl, onOpenModelSource, onOpenSource, shap, ticker]);

  const mertonPoint = useMemo(
    () => selectMertonOverlayPoint(marketOverlay),
    [marketOverlay],
  );
  const mertonDtd =
    typeof mertonPoint?.merton_dtd === "number" && Number.isFinite(mertonPoint.merton_dtd)
      ? mertonPoint.merton_dtd
      : null;
  const naiveEdf =
    typeof mertonPoint?.naive_edf === "number" && Number.isFinite(mertonPoint.naive_edf)
      ? mertonPoint.naive_edf
      : null;
  const equityVol1Y =
    typeof mertonPoint?.equity_volatility_1y === "number" &&
    Number.isFinite(mertonPoint.equity_volatility_1y)
      ? mertonPoint.equity_volatility_1y
      : null;
  const mertonTradeDate = mertonPoint?.trade_date ?? marketOverlay?.as_of ?? null;
  const dtdFlagLabel = formatMertonDtdFlagLabelVi(mertonPoint?.dtd_flag);

  const mertonBadge = useMemo(() => {
    if (mertonDtd === null) {
      return {
        label: mertonPoint?.dtd_flag ? dtdFlagLabel : "Chưa có dữ liệu",
        bg: colors.surface.surfaceMuted,
        fg: colors.ink.muted,
      };
    }
    if (mertonDtd < 1.5) {
      return {
        label: `${formatNumberVi(mertonDtd, 2)} σ · Cảnh báo`,
        bg: colors.risk.highSoft,
        fg: colors.risk.high,
      };
    }
    if (mertonDtd < 2.5) {
      return {
        label: `${formatNumberVi(mertonDtd, 2)} σ · Theo dõi`,
        bg: colors.risk.midSoft,
        fg: colors.risk.mid,
      };
    }
    return {
      label: `${formatNumberVi(mertonDtd, 2)} σ · Vùng đệm tốt`,
      bg: colors.risk.lowSoft,
      fg: colors.risk.low,
    };
  }, [colors, dtdFlagLabel, mertonDtd, mertonPoint?.dtd_flag]);

  const isOutlier = Boolean(
    anomalyDrivers?.statistical_outlier_flag || anomalyDrivers?.is_multivariate_outlier,
  );
  const anomalyBadge = isOutlier
    ? { label: "Bất thường thống kê", bg: colors.risk.highSoft, fg: colors.risk.high }
    : { label: "Phân bố bình thường", bg: colors.risk.lowSoft, fg: colors.risk.low };

  const handleInspectMerton = () => {
    const dtdDisplay = mertonDtd !== null ? `${formatNumberVi(mertonDtd, 2)} σ` : dtdFlagLabel;
    onOpenSource({
      kind: "model",
      title: "Đối chứng Thị trường · Merton DTD",
      ticker,
      provenance: {
        primaryLabel: "Khoảng cách vỡ nợ (Merton DTD)",
        primaryValue: dtdDisplay,
        statusLabel: dtdFlagLabel,
        statusTone:
          mertonDtd === null
            ? "neutral"
            : mertonDtd < 1.5
              ? "high"
              : mertonDtd < 2.5
                ? "mid"
                : "low",
        periodEndDate: mertonTradeDate,
        modelVersion: latestMl?.model_version ?? "merton_dtd_v2",
        modelRole: "SCREENING_INDICATOR",
        explanationVi:
          "Mô hình Merton Distance-to-Default kết hợp vốn hóa EOD, biến động cổ phiếu 1 năm và điểm vỡ nợ từ nợ vay BCTC.",
        evidenceItems: [
          { label: "Xác suất EDF 1 năm", value: formatPercentVi(naiveEdf, { decimals: 2 }), mono: true },
          {
            label: "Biến động giá 1 năm",
            value: formatPercentVi(equityVol1Y, { decimals: 1 }),
            mono: true,
          },
          { label: "Trạng thái dữ liệu", value: dtdFlagLabel },
        ],
      },
    });
  };

  const handleInspectAnomalyDriver = (drv: AnomalyDriverItem) => {
    if (isCatalogRatioName(drv.metric_name)) {
      onOpenSource({
        kind: "ratio",
        ratioName: drv.metric_name,
        ticker,
        periodEndDate: anomalyDrivers?.period_end_date,
        labelVi: getCatalogRatioLabelVi(drv.metric_name),
        displayValue: formatRatioByTypeVi(
          drv.company_value,
          resolveMlFeatureFormatType(drv.metric_name),
        ),
        formatType: resolveMlFeatureFormatType(drv.metric_name),
      });
      return;
    }
    const fmt = resolveMlFeatureFormatType(drv.metric_name);
    onOpenSource({
      kind: "model",
      title: sanitizeTextVi(drv.display_name_vn, "Yếu tố bất thường thống kê"),
      ticker,
      provenance: {
        primaryLabel: "Độ lệch chuẩn so với ngành (Z-Score)",
        primaryValue: formatSignedZ(drv.sector_z),
        statusLabel: DIRECTION_LABELS_VI[drv.direction_vs_sector] ?? "So với ngành",
        statusTone: Math.abs(drv.sector_z) >= 2 ? "high" : "mid",
        periodEndDate: anomalyDrivers?.period_end_date ?? latestMl?.period_end_date,
        periodType: anomalyDrivers?.period_type ?? periodType,
        statementScope: anomalyDrivers?.statement_scope,
        modelVersion: latestMl?.model_version ?? "isolation_forest_v2",
        modelRole: "SCREENING_INDICATOR",
        explanationVi:
          "Chỉ tiêu được trích xuất từ mô hình phát hiện bất thường đa biến (Isolation Forest + Z-Score nội ngành).",
        evidenceItems: [
          {
            label: "Giá trị doanh nghiệp",
            value: formatRatioByTypeVi(drv.company_value, fmt),
            mono: true,
          },
          {
            label: "Trung vị ngành",
            value: formatRatioByTypeVi(drv.peer_median, fmt),
            mono: true,
          },
          {
            label: "Số doanh nghiệp đối chiếu",
            value: `${formatIntegerVi(drv.peer_count)} DN`,
            mono: true,
          },
        ],
      },
    });
  };

  return (
    <View testID="s08-model-summary-panel" style={{ gap: spacing[3] }}>
      {/* 1. SHAP Waterfall Decomposition */}
      <View
        testID="s12-shap-card"
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing.semantic.cardPadding,
            gap: spacing["2_5"],
          },
        ]}
      >
        <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
          <View style={styles.flexOne}>
            <Text
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.sectionTitle.fontSize,
                fontWeight: "600",
              }}
            >
              Giải trình SHAP (Đóng góp vào 1Y PD)
            </Text>
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {latestMl
                ? `Kỳ ${formatPeriodLabelVi(latestMl.period_end_date, latestMl.period_type)} · Chạm thanh để xem nguồn`
                : "Phân rã nhân tố tăng và giảm xác suất kiệt quệ"}
            </Text>
          </View>
          {latestMl ? <RiskTierBadge tier={latestMl.risk_tier} compact /> : null}
        </View>

        <ShapWaterfallSvg
          testID="s12-shap-waterfall"
          drivers={shapDrivers}
          baseValue={shap?.base_value}
          predictionScore={shap?.prediction_score}
          otherFeaturesDelta={shap?.other_features_delta}
        />
      </View>

      {/* 2. Merton Distance-to-Default Breakdown */}
      {marketOverlayLoading && !marketOverlay ? (
        <SkeletonShimmer height={132} testID="s12-merton-skeleton" />
      ) : marketOverlayError && !marketOverlay ? (
        <ErrorRetry
          testID="s12-merton-error"
          title="Không thể tải dữ liệu Merton DTD"
          message={marketOverlayErrorMessage ?? "Vui lòng thử lại."}
          onRetry={onRetryMarketOverlay}
        />
      ) : (
        <View
          testID="s12-merton-card"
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
              Đối chứng Thị trường · Merton DTD
            </Text>
            <View
              style={[
                styles.statusPill,
                { backgroundColor: mertonBadge.bg, borderRadius: radius.sm },
              ]}
            >
              <Text
                maxFontSizeMultiplier={1.4}
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: mertonBadge.fg,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "700",
                  },
                ]}
              >
                {mertonBadge.label}
              </Text>
            </View>
          </View>

          <View style={[styles.kpiGrid, { gap: spacing[2] }]}>
            <View
              style={[
                styles.metricTile,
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
                Khoảng cách vỡ nợ (DTD)
              </Text>
              <Text
                selectable
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.monoKpi.fontSize,
                    fontWeight: "700",
                    marginTop: 2,
                  },
                ]}
              >
                {mertonDtd !== null ? `${formatNumberVi(mertonDtd, 2)} σ` : "—"}
              </Text>
              <Text
                numberOfLines={2}
                style={{
                  color: colors.ink.subtle,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  marginTop: 2,
                }}
              >
                {dtdFlagLabel}
              </Text>
            </View>

            <View
              style={[
                styles.metricTile,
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
                EDF 1 năm (Thị trường)
              </Text>
              <Text
                selectable
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.monoKpi.fontSize,
                    fontWeight: "700",
                    marginTop: 2,
                  },
                ]}
              >
                {formatPercentVi(naiveEdf, { decimals: 2 })}
              </Text>
              <Text
                numberOfLines={2}
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.subtle,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    marginTop: 2,
                  },
                ]}
              >
                {`Biến động 1Y: ${formatPercentVi(equityVol1Y, { decimals: 1 })}`}
              </Text>
            </View>
          </View>

          <View style={[styles.footerMetaRow, { gap: spacing[2] }]}>
            <Text
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                flex: 1,
              }}
            >
              {mertonTradeDate
                ? `Dữ liệu thị trường EOD đến ${formatDateVi(mertonTradeDate)}`
                : "Kết hợp giá cổ phiếu EOD và cấu trúc nợ ngắn/dài hạn."}
            </Text>
            <Pressable
              testID="s12-merton-source-btn"
              onPress={handleInspectMerton}
              hitSlop={{ top: 6, bottom: 6, left: 4, right: 4 }}
              accessibilityRole="button"
              accessibilityLabel="Kiểm chứng nguồn mô hình Merton"
              style={({ pressed }) => [
                styles.inlineAction,
                {
                  backgroundColor: pressed
                    ? colors.surface.surfaceHover
                    : colors.brand.accentSoft,
                  borderRadius: radius.sm,
                  paddingHorizontal: spacing[2],
                  paddingVertical: 4,
                  gap: 4,
                },
              ]}
            >
              <FileCheckIcon size={13} color={colors.brand.accentInk} />
              <Text
                style={{
                  color: colors.brand.accentInk,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                }}
              >
                Nguồn Merton
              </Text>
            </Pressable>
          </View>
        </View>
      )}

      {/* 3. Multivariate Anomaly Drivers */}
      {anomalyDriversLoading && !anomalyDrivers ? (
        <SkeletonShimmer height={132} testID="s12-anomaly-skeleton" />
      ) : anomalyDriversError && !anomalyDrivers ? (
        <ErrorRetry
          testID="s12-anomaly-error"
          title="Không thể tải nhân tố bất thường thống kê"
          message={anomalyDriversErrorMessage ?? "Vui lòng thử lại."}
          onRetry={onRetryAnomalyDrivers}
        />
      ) : (
        <View
          testID="s12-anomaly-card"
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
              Bất thường đa biến &amp; Lệch chuẩn ngành
            </Text>
            <View
              style={[
                styles.statusPill,
                { backgroundColor: anomalyBadge.bg, borderRadius: radius.sm },
              ]}
            >
              <Text
                maxFontSizeMultiplier={1.4}
                style={{
                  color: anomalyBadge.fg,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "700",
                }}
              >
                {anomalyBadge.label}
              </Text>
            </View>
          </View>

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
            {`Phân vị bất thường đa biến: ${formatPercentVi(
              anomalyDrivers?.anomaly_percentile_rank ?? latestMl?.anomaly_percentile_rank,
              { alreadyPercent: true, decimals: 1 },
            )}`}
          </Text>

          {!anomalyDrivers || anomalyDrivers.drivers.length === 0 ? (
            <Text
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              Chưa ghi nhận chỉ tiêu lệch chuẩn đáng kể so với trung vị ngành cho lát cắt này.
            </Text>
          ) : (
            <View style={{ gap: spacing["1_5"] }}>
              {anomalyDrivers.drivers.map((drv, idx) => {
                const fmt = resolveMlFeatureFormatType(drv.metric_name);
                const zColor =
                  Math.abs(drv.sector_z) >= 2 ? colors.risk.high : colors.risk.mid;
                return (
                  <Pressable
                    key={`${drv.metric_name}-${idx}`}
                    testID={`s12-anomaly-driver-${idx}`}
                    onPress={() => handleInspectAnomalyDriver(drv)}
                    accessibilityRole="button"
                    accessibilityLabel={`Nhân tố bất thường: ${sanitizeTextVi(drv.display_name_vn, "Chỉ tiêu đặc trưng")}`}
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
                        {sanitizeTextVi(drv.display_name_vn, "Chỉ tiêu đặc trưng")}
                      </Text>
                      <Text
                        style={[
                          TABULAR_NUMS_STYLE,
                          {
                            color: colors.ink.muted,
                            fontFamily: typography.fontFamily.sansPrimary,
                            fontSize: typography.scale.caption.fontSize,
                            marginTop: 2,
                          },
                        ]}
                      >
                        {`DN: ${formatRatioByTypeVi(drv.company_value, fmt)} · TV ngành: ${formatRatioByTypeVi(drv.peer_median, fmt)} (${formatIntegerVi(drv.peer_count)} DN)`}
                      </Text>
                    </View>
                    <View style={styles.zScoreCol}>
                      <Text
                        style={[
                          TABULAR_NUMS_STYLE,
                          {
                            color: zColor,
                            fontFamily: typography.fontFamily.monoPrimary,
                            fontSize: typography.scale.monoCell.fontSize,
                            fontWeight: "700",
                          },
                        ]}
                      >
                        {formatSignedZ(drv.sector_z)}
                      </Text>
                      <ChevronRightIcon size={14} color={colors.ink.subtle} />
                    </View>
                  </Pressable>
                );
              })}
            </View>
          )}
        </View>
      )}

      {/* 4. Model Version & Quantitative Governance */}
      {!latestMl ? (
        <EmptyState
          title="Chưa có kết quả mô hình định lượng"
          description="Doanh nghiệp chưa có đủ chuỗi kỳ công bố hợp lệ để đánh giá mô hình cho lát cắt này."
        />
      ) : (
        <View
          testID="s12-governance-card"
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
              Quản trị mô hình &amp; Phân cụm đặc trưng
            </Text>
          </View>

          <View style={{ gap: 6 }}>
            <View style={styles.kvRow}>
              <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>
                Phiên bản mô hình
              </Text>
              <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }]}>
                {latestMl.model_version ?? "mới nhất"}
              </Text>
            </View>
            <View style={styles.kvRow}>
              <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>
                Vai trò mô hình
              </Text>
              <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600", flexShrink: 1, textAlign: "right" }}>
                {formatModelRoleLabelVi(latestMl.model_role)}
              </Text>
            </View>
            <View style={styles.kvRow}>
              <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>
                Nhóm cấu trúc tài chính
              </Text>
              <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600", flexShrink: 1, textAlign: "right" }}>
                {sanitizeTextVi(latestMl.cluster_archetype_name, "Chưa phân cụm")}
              </Text>
            </View>
          </View>

          <Pressable
            testID="s08-model-inspect-btn"
            onPress={() =>
              onOpenModelSource(
                "Xác suất kiệt quệ 1 năm (1Y PD)",
                "Mô hình hiệu chỉnh toàn chu kỳ",
                formatPercentVi(latestMl.calibrated_distress_prob, { decimals: 1 }),
                latestMl,
              )
            }
            accessibilityRole="button"
            accessibilityLabel="Kiểm chứng nguồn mô hình định lượng 1Y PD"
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
                Kiểm chứng nguồn dữ liệu mô hình
              </Text>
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
                {`1Y PD: ${formatPercentVi(latestMl.calibrated_distress_prob, { decimals: 1 })} · Z″: ${formatNumberVi(latestMl.altman_z_double_prime, 2)} · F-Score: ${formatIntegerVi(latestMl.piotroski_f_score)}/9`}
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
  sectionHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
  },
  statusPill: {
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderCurve: "continuous",
  },
  kpiGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  metricTile: {
    flex: 1,
    minWidth: 138,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  footerMetaRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
  },
  inlineAction: {
    flexDirection: "row",
    alignItems: "center",
    minHeight: 32,
    borderCurve: "continuous",
  },
  listRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderWidth: 1,
    borderCurve: "continuous",
  },
  zScoreCol: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
  },
  kvRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
});
