import React, { useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import Svg, { Path } from "react-native-svg";

import type { CompanyProfileResponse, SourceDrawerRequest } from "@/api/queries/company";
import { formatNegativeEquityLabel } from "@/compliance/legal";
import {
  getCatalogRatioLabelVi,
  type CatalogRatioName,
} from "@/compliance/ratio-lineage-catalog";
import { FileCheckIcon } from "@/components";
import type { PeriodType } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  MULTIPLY_SIGN,
  TABULAR_NUMS_STYLE,
  formatMultipleVi,
  formatPercentVi,
  formatPeriodLabelVi,
} from "@/utils/format-vn";

export type DuPontPoint = CompanyProfileResponse["dupont_series"][number];

type DuPontViewMode = "tree" | "history";
type PillarTone = "roe" | "profitability" | "turnover" | "leverage";

export interface DuPontCardProps {
  readonly ticker: string;
  readonly dupontSeries: readonly DuPontPoint[];
  readonly ratiosTable?: readonly Record<string, unknown>[];
  readonly latestRatioRow: Record<string, unknown> | null;
  readonly periodType: PeriodType;
  readonly periodEndDate?: string | null;
  readonly fallbackPeriodEndDate?: string;
  readonly latestTaxonomyVersion?: string | null;
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
}

function readRowNumber(
  row: Record<string, unknown> | null,
  field: string,
): number | null {
  if (!row) return null;
  const val = row[field];
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

function readRowString(
  row: Record<string, unknown> | null,
  field: string,
): string | null {
  if (!row) return null;
  const val = row[field];
  return typeof val === "string" && val.trim().length > 0 ? val : null;
}

function TreeConnectorSvg({
  variant,
  strokeColor,
  operatorBg,
  operatorBorder,
  operatorText,
  pillRadius,
  captionSize,
  monoFont,
}: {
  readonly variant: "rootToTwo" | "leftToTwo" | "leftToThree";
  readonly strokeColor: string;
  readonly operatorBg: string;
  readonly operatorBorder: string;
  readonly operatorText: string;
  readonly pillRadius: number;
  readonly captionSize: number;
  readonly monoFont: string;
}): React.ReactElement {
  const pathD =
    variant === "rootToTwo"
      ? "M 100 0 L 100 10 M 50 10 L 150 10 M 50 10 L 50 22 M 150 10 L 150 22"
      : variant === "leftToTwo"
        ? "M 50 0 L 50 22 M 50 10 L 150 10 L 150 22"
        : "M 50 0 L 50 10 M 33 10 L 167 10 M 33 10 L 33 22 M 100 10 L 100 22 M 167 10 L 167 22";

  return (
    <View style={styles.connectorWrap} pointerEvents="none">
      <Svg width="100%" height={22} viewBox="0 0 200 22" preserveAspectRatio="none">
        <Path
          d={pathD}
          stroke={strokeColor}
          strokeWidth={1.5}
          fill="none"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </Svg>
      <View
        style={[
          styles.operatorBadge,
          {
            backgroundColor: operatorBg,
            borderColor: operatorBorder,
            borderRadius: pillRadius,
          },
        ]}
      >
        <Text
          style={{
            color: operatorText,
            fontFamily: monoFont,
            fontSize: captionSize,
            fontWeight: "700",
          }}
        >
          {MULTIPLY_SIGN}
        </Text>
      </View>
    </View>
  );
}

export function DuPontCard({
  ticker,
  dupontSeries,
  ratiosTable,
  latestRatioRow,
  periodType,
  periodEndDate,
  fallbackPeriodEndDate,
  latestTaxonomyVersion,
  onOpenSource,
}: DuPontCardProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [selectedPeriod, setSelectedPeriod] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<DuPontViewMode>("tree");

  const sortedDupont = useMemo(
    () =>
      [...dupontSeries].sort((a, b) =>
        b.period_end_date.localeCompare(a.period_end_date),
      ),
    [dupontSeries],
  );

  const activeDupont = useMemo(() => {
    if (sortedDupont.length === 0) return null;
    const preferred = selectedPeriod ?? periodEndDate ?? null;
    if (preferred) {
      const match = sortedDupont.find((d) => d.period_end_date === preferred);
      if (match) return match;
    }
    return sortedDupont[0] ?? null;
  }, [periodEndDate, selectedPeriod, sortedDupont]);

  const historyRows = useMemo(() => sortedDupont.slice(0, 12), [sortedDupont]);

  const openCatalogRatio = (
    ratioName: CatalogRatioName,
    displayValue: string,
    targetDate: string,
    labelVi: string,
    formatType: "PERCENT" | "MULTIPLE",
  ) => {
    onOpenSource({
      kind: "ratio",
      ratioName,
      ticker,
      periodEndDate: targetDate,
      labelVi: labelVi || getCatalogRatioLabelVi(ratioName),
      displayValue,
      formatType,
    });
  };

  const openDirectProvenance = (
    title: string,
    primaryLabel: string,
    primaryValue: string,
    formulaText: string,
    targetDate: string,
    taxonomyVersion?: string | null,
  ) => {
    onOpenSource({
      kind: "statement_row",
      title,
      ticker,
      provenance: {
        primaryLabel,
        primaryValue,
        statusLabel:
          activeDupont?.dupont_valid_flag === false
            ? "Cần lưu ý mẫu số"
            : "Phân tách DuPont",
        statusTone: activeDupont?.dupont_valid_flag === false ? "mid" : "low",
        periodEndDate: targetDate,
        periodType,
        taxonomyVersion: taxonomyVersion ?? latestTaxonomyVersion,
        formulaText,
        explanationVi:
          "Thành phần được lấy trực tiếp từ chuỗi phân tách DuPont 5 nhân tố đã kiểm định trên hồ sơ doanh nghiệp.",
      },
    });
  };

  const activeRatioRow = useMemo(() => {
    if (!activeDupont) return latestRatioRow;
    const targetDate = activeDupont.period_end_date.slice(0, 10);
    if (ratiosTable && ratiosTable.length > 0) {
      const exact = ratiosTable.find(
        (row) => String(row.period_end_date ?? "").slice(0, 10) === targetDate,
      );
      if (exact) return exact;
    }
    if (
      latestRatioRow &&
      String(latestRatioRow.period_end_date ?? "").slice(0, 10) === targetDate
    ) {
      return latestRatioRow;
    }
    return null;
  }, [activeDupont, latestRatioRow, ratiosTable]);

  const dupontDate = activeDupont?.period_end_date ?? fallbackPeriodEndDate ?? "";
  const roeTotalFlag = readRowString(activeRatioRow, "roe_total_flag");
  const roeNumeric = activeDupont
    ? activeDupont.roe_total
    : readRowNumber(activeRatioRow, "roe_total");
  const roeDupontDisplay =
    formatNegativeEquityLabel(roeTotalFlag) ??
    formatPercentVi(roeNumeric, { decimals: 1 });
  const roaVal = readRowNumber(activeRatioRow, "roa");
  const netMarginVal = readRowNumber(activeRatioRow, "net_profit_margin");

  const getPillarColors = (tone: PillarTone) => {
    switch (tone) {
      case "roe":
        return {
          accent: colors.brand.accentInk,
          bg: colors.brand.accentSoft,
          border: colors.brand.accentInk,
        };
      case "profitability":
        return {
          accent: colors.risk.low,
          bg: colors.risk.lowSoft,
          border: colors.border.default,
        };
      case "turnover":
        return {
          accent: colors.risk.mid,
          bg: colors.risk.midSoft,
          border: colors.border.default,
        };
      case "leverage":
      default:
        return {
          accent: colors.ink.muted,
          bg: colors.surface.surfaceMuted,
          border: colors.border.default,
        };
    }
  };

  const nodeStyle = (tone: PillarTone, pressed: boolean) => {
    const palette = getPillarColors(tone);
    return {
      backgroundColor: pressed ? colors.surface.surfaceHover : palette.bg,
      borderColor: palette.border,
      borderLeftColor: palette.accent,
      borderLeftWidth: 3,
      borderRadius: radius.md,
      paddingHorizontal: spacing[2],
      paddingVertical: spacing[2],
    };
  };

  const renderFactorTile = (opts: {
    readonly testID: string;
    readonly title: string;
    readonly hint: string;
    readonly valueText: string;
    readonly tone: PillarTone;
    readonly a11yLabel: string;
    readonly layout: "half" | "third";
    readonly onPress: () => void;
  }) => {
    const palette = getPillarColors(opts.tone);
    return (
      <Pressable
        testID={opts.testID}
        onPress={opts.onPress}
        accessibilityRole="button"
        accessibilityLabel={opts.a11yLabel}
        style={({ pressed }) => [
          opts.layout === "half" ? styles.dupontHalfTile : styles.dupontThirdTile,
          nodeStyle(opts.tone, pressed),
        ]}
      >
        <Text
          maxFontSizeMultiplier={1.5}
          style={{
            color: palette.accent,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            fontWeight: "600",
          }}
        >
          {opts.title}
        </Text>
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
          {opts.valueText}
        </Text>
        <Text
          maxFontSizeMultiplier={1.4}
          numberOfLines={1}
          style={{
            color: colors.ink.subtle,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
          }}
        >
          {opts.hint}
        </Text>
      </Pressable>
    );
  };

  const connectorProps = {
    strokeColor: colors.border.strong,
    operatorBg: colors.surface.surface,
    operatorBorder: colors.border.strong,
    operatorText: colors.ink.muted,
    pillRadius: radius.pill,
    captionSize: typography.scale.caption.fontSize,
    monoFont: typography.fontFamily.monoPrimary,
  };

  return (
    <View
      testID="s10-dupont-card"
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
        <View style={styles.flexOne}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              fontWeight: "600",
            }}
          >
            Phân tách ROE DuPont (5 nhân tố)
          </Text>
          {activeDupont && viewMode === "tree" ? (
            <Text
              maxFontSizeMultiplier={1.5}
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {`Kỳ ${formatPeriodLabelVi(activeDupont.period_end_date, periodType)} · Chạm từng nhánh để truy nguồn`}
            </Text>
          ) : null}
        </View>

        {sortedDupont.length > 0 ? (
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
              testID="s10-dupont-mode-tree"
              onPress={() => setViewMode("tree")}
              accessibilityRole="tab"
              accessibilityLabel="Xem sơ đồ cây DuPont"
              accessibilityState={{ selected: viewMode === "tree" }}
              style={[
                styles.modeBtn,
                {
                  backgroundColor:
                    viewMode === "tree" ? colors.brand.primary : "transparent",
                  borderRadius: radius.sm,
                },
              ]}
            >
              <Text
                maxFontSizeMultiplier={1.4}
                style={{
                  color:
                    viewMode === "tree"
                      ? colors.brand.primaryForeground
                      : colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                }}
              >
                Sơ đồ cây
              </Text>
            </Pressable>
            <Pressable
              testID="s10-dupont-mode-history"
              onPress={() => setViewMode("history")}
              accessibilityRole="tab"
              accessibilityLabel={`Xem lịch sử DuPont ${historyRows.length} kỳ`}
              accessibilityState={{ selected: viewMode === "history" }}
              style={[
                styles.modeBtn,
                {
                  backgroundColor:
                    viewMode === "history" ? colors.brand.primary : "transparent",
                  borderRadius: radius.sm,
                },
              ]}
            >
              <Text
                maxFontSizeMultiplier={1.4}
                style={{
                  color:
                    viewMode === "history"
                      ? colors.brand.primaryForeground
                      : colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                }}
              >
                {`Lịch sử (${historyRows.length} kỳ)`}
              </Text>
            </Pressable>
          </View>
        ) : null}
      </View>

      {!activeDupont ? (
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.bodyCompact.fontSize,
          }}
        >
          Chưa có dữ liệu phân tách DuPont cho phạm vi báo cáo này.
        </Text>
      ) : viewMode === "history" ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false}>
          <View testID="s10-dupont-history-table" style={styles.historyTable}>
            <View
              style={[
                styles.historyHeaderRow,
                {
                  backgroundColor: colors.surface.surfaceMuted,
                  borderBottomColor: colors.border.default,
                  borderRadius: radius.sm,
                  paddingHorizontal: spacing[2],
                  paddingVertical: spacing["1_5"],
                },
              ]}
            >
              <Text style={[styles.colPeriod, { color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }]}>
                Kỳ
              </Text>
              <Text style={[styles.colMetric, { color: colors.risk.low, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }]}>
                Thuế
              </Text>
              <Text style={[styles.colMetric, { color: colors.risk.low, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }]}>
                Lãi vay
              </Text>
              <Text style={[styles.colMetric, { color: colors.risk.low, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }]}>
                Biên EBIT
              </Text>
              <Text style={[styles.colMetric, { color: colors.risk.mid, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }]}>
                VQ TS
              </Text>
              <Text style={[styles.colMetric, { color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }]}>
                Đòn bẩy
              </Text>
              <Text style={[styles.colMetric, { color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }]}>
                ROE tổng
              </Text>
            </View>
            {historyRows.map((dp, idx) => {
              const isSelected = dp.period_end_date === activeDupont.period_end_date;
              const isLast = idx === historyRows.length - 1;
              return (
                <Pressable
                  key={dp.period_end_date}
                  testID={`s10-dupont-history-row-${idx}`}
                  onPress={() => {
                    setSelectedPeriod(dp.period_end_date);
                    setViewMode("tree");
                  }}
                  accessibilityRole="button"
                  accessibilityLabel={`Xem sơ đồ DuPont kỳ ${formatPeriodLabelVi(dp.period_end_date, periodType)}`}
                  style={({ pressed }) => [
                    styles.historyDataRow,
                    {
                      backgroundColor: pressed
                        ? colors.surface.surfaceHover
                        : isSelected
                          ? colors.brand.accentSoft
                          : "transparent",
                      borderBottomColor: colors.border.default,
                      borderBottomWidth: isLast ? 0 : StyleSheet.hairlineWidth,
                      paddingHorizontal: spacing[2],
                      paddingVertical: spacing[2],
                    },
                  ]}
                >
                  <Text style={[styles.colPeriod, { color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }]}>
                    {formatPeriodLabelVi(dp.period_end_date, periodType)}
                  </Text>
                  <Text style={[styles.colMetric, TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
                    {formatPercentVi(dp.tax_burden, { decimals: 1 })}
                  </Text>
                  <Text style={[styles.colMetric, TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
                    {formatPercentVi(dp.interest_burden, { decimals: 1 })}
                  </Text>
                  <Text style={[styles.colMetric, TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
                    {formatPercentVi(dp.ebit_margin, { decimals: 1 })}
                  </Text>
                  <Text style={[styles.colMetric, TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
                    {formatMultipleVi(dp.asset_turnover, 2)}
                  </Text>
                  <Text style={[styles.colMetric, TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
                    {formatMultipleVi(dp.equity_multiplier_total, 2)}
                  </Text>
                  <Text style={[styles.colMetric, TABULAR_NUMS_STYLE, { color: colors.brand.accentInk, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }]}>
                    {formatPercentVi(dp.roe_total, { decimals: 1 })}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        </ScrollView>
      ) : (
        <View style={{ gap: 2 }}>
          {sortedDupont.length > 1 ? (
            <ScrollView
              horizontal
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={{ gap: spacing["1_5"], paddingBottom: spacing["1_5"] }}
            >
              {sortedDupont.slice(0, 8).map((dp) => {
                const selected = dp.period_end_date === activeDupont.period_end_date;
                return (
                  <Pressable
                    key={dp.period_end_date}
                    onPress={() => setSelectedPeriod(dp.period_end_date)}
                    accessibilityRole="button"
                    accessibilityLabel={`Xem DuPont kỳ ${formatPeriodLabelVi(dp.period_end_date, periodType)}`}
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
                      {formatPeriodLabelVi(dp.period_end_date, periodType)}
                    </Text>
                  </Pressable>
                );
              })}
            </ScrollView>
          ) : null}

          {activeDupont.dupont_valid_flag === false ? (
            <View
              style={[
                styles.dupontNotice,
                {
                  backgroundColor: colors.risk.midSoft,
                  borderRadius: radius.md,
                  padding: spacing[2],
                  marginBottom: spacing[1],
                },
              ]}
            >
              <Text
                style={{
                  color: colors.risk.mid,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                }}
              >
                Mẫu số vốn chủ sở hữu hoặc tổng tài sản không dương; các nhánh phụ thuộc được bảo toàn N/A.
              </Text>
            </View>
          ) : null}

          {/* Level 1: ROE Tổng */}
          <Pressable
            testID="s10-dupont-roe"
            onPress={() =>
              openCatalogRatio("roe_total", roeDupontDisplay, dupontDate, "ROE Tổng", "PERCENT")
            }
            accessibilityRole="button"
            accessibilityLabel={`ROE Tổng (VCSH bình quân): ${roeDupontDisplay}`}
            style={({ pressed }) => [
              styles.dupontNode,
              nodeStyle("roe", pressed),
              { padding: spacing["2_5"] },
            ]}
          >
            <View style={styles.flexOne}>
              <Text
                style={{
                  color: colors.brand.accentInk,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "700",
                }}
              >
                ROE Tổng (VCSH bình quân)
              </Text>
              <Text
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                }}
              >
                {`= ROA ${MULTIPLY_SIGN} Đòn bẩy tài chính`}
              </Text>
            </View>
            <View style={styles.dupontRight}>
              <Text
                selectable
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.sectionTitle.fontSize,
                    fontWeight: "700",
                  },
                ]}
              >
                {roeDupontDisplay}
              </Text>
              <FileCheckIcon size={14} color={colors.brand.accentInk} />
            </View>
          </Pressable>

          <TreeConnectorSvg variant="rootToTwo" {...connectorProps} />

          {/* Level 2: ROA × Leverage */}
          <View style={[styles.twoColRow, { gap: spacing[2] }]}>
            {renderFactorTile({
              testID: "s10-dupont-roa",
              title: "ROA",
              hint: `= Biên LN ròng ${MULTIPLY_SIGN} VQ TS`,
              valueText: formatPercentVi(roaVal, { decimals: 1 }),
              tone: "profitability",
              a11yLabel: `ROA: ${formatPercentVi(roaVal, { decimals: 1 })}`,
              layout: "half",
              onPress: () =>
                openCatalogRatio(
                  "roa",
                  formatPercentVi(roaVal, { decimals: 1 }),
                  dupontDate,
                  "ROA",
                  "PERCENT",
                ),
            })}
            {renderFactorTile({
              testID: "s10-dupont-leverage",
              title: "Đòn bẩy (TS / VCSH)",
              hint: "Tổng TS / VCSH BQ",
              valueText: formatMultipleVi(activeDupont.equity_multiplier_total, 2),
              tone: "leverage",
              a11yLabel: `Đòn bẩy tài chính (TS/VCSH): ${formatMultipleVi(activeDupont.equity_multiplier_total, 2)}`,
              layout: "half",
              onPress: () =>
                openDirectProvenance(
                  "Hệ số đòn bẩy tài chính (DuPont)",
                  "Tổng tài sản / VCSH bình quân",
                  formatMultipleVi(activeDupont.equity_multiplier_total, 2),
                  "Tổng tài sản bình quân / Vốn chủ sở hữu bình quân",
                  dupontDate,
                  activeDupont.taxonomy_version,
                ),
            })}
          </View>

          <TreeConnectorSvg variant="leftToTwo" {...connectorProps} />

          {/* Level 3: Net Profit Margin × Asset Turnover */}
          <View style={[styles.twoColRow, { gap: spacing[2] }]}>
            {renderFactorTile({
              testID: "s10-dupont-net-margin",
              title: "Biên lợi nhuận ròng",
              hint: "Thuế × Lãi vay × EBIT",
              valueText: formatPercentVi(netMarginVal, { decimals: 1 }),
              tone: "profitability",
              a11yLabel: `Biên lợi nhuận ròng: ${formatPercentVi(netMarginVal, { decimals: 1 })}`,
              layout: "half",
              onPress: () =>
                openCatalogRatio(
                  "net_profit_margin",
                  formatPercentVi(netMarginVal, { decimals: 1 }),
                  dupontDate,
                  "Biên lợi nhuận ròng",
                  "PERCENT",
                ),
            })}
            {renderFactorTile({
              testID: "s10-dupont-asset-turnover",
              title: "Vòng quay tài sản",
              hint: "Doanh thu / TS BQ",
              valueText: formatMultipleVi(activeDupont.asset_turnover, 2),
              tone: "turnover",
              a11yLabel: `Vòng quay tổng tài sản: ${formatMultipleVi(activeDupont.asset_turnover, 2)}`,
              layout: "half",
              onPress: () =>
                openCatalogRatio(
                  "asset_turnover",
                  formatMultipleVi(activeDupont.asset_turnover, 2),
                  dupontDate,
                  "Vòng quay tổng tài sản",
                  "MULTIPLE",
                ),
            })}
          </View>

          <TreeConnectorSvg variant="leftToThree" {...connectorProps} />

          {/* Level 4: Tax Burden × Interest Burden × EBIT Margin */}
          <View style={[styles.twoColRow, { gap: spacing["1_5"] }]}>
            {renderFactorTile({
              testID: "s10-dupont-tax-burden",
              title: "Gánh nặng thuế",
              hint: "LNST / LNTT",
              valueText: formatPercentVi(activeDupont.tax_burden, { decimals: 1 }),
              tone: "profitability",
              a11yLabel: `Gánh nặng thuế: ${formatPercentVi(activeDupont.tax_burden, { decimals: 1 })}`,
              layout: "third",
              onPress: () =>
                openDirectProvenance(
                  "Gánh nặng thuế (DuPont)",
                  "LNST / Lợi nhuận trước thuế",
                  formatPercentVi(activeDupont.tax_burden, { decimals: 1 }),
                  "Lợi nhuận sau thuế TNDN / Tổng lợi nhuận kế toán trước thuế",
                  dupontDate,
                  activeDupont.taxonomy_version,
                ),
            })}
            {renderFactorTile({
              testID: "s10-dupont-interest-burden",
              title: "Gánh nặng lãi vay",
              hint: "LNTT / EBIT",
              valueText: formatPercentVi(activeDupont.interest_burden, { decimals: 1 }),
              tone: "profitability",
              a11yLabel: `Gánh nặng lãi vay: ${formatPercentVi(activeDupont.interest_burden, { decimals: 1 })}`,
              layout: "third",
              onPress: () =>
                openDirectProvenance(
                  "Gánh nặng lãi vay (DuPont)",
                  "Lợi nhuận trước thuế / EBIT",
                  formatPercentVi(activeDupont.interest_burden, { decimals: 1 }),
                  "Tổng lợi nhuận kế toán trước thuế / Lợi nhuận trước lãi vay và thuế",
                  dupontDate,
                  activeDupont.taxonomy_version,
                ),
            })}
            {renderFactorTile({
              testID: "s10-dupont-ebit-margin",
              title: "Biên EBIT",
              hint: "EBIT / Doanh thu",
              valueText: formatPercentVi(activeDupont.ebit_margin, { decimals: 1 }),
              tone: "profitability",
              a11yLabel: `Biên EBIT: ${formatPercentVi(activeDupont.ebit_margin, { decimals: 1 })}`,
              layout: "third",
              onPress: () =>
                openCatalogRatio(
                  "ebit_margin",
                  formatPercentVi(activeDupont.ebit_margin, { decimals: 1 }),
                  dupontDate,
                  "Biên EBIT",
                  "PERCENT",
                ),
            })}
          </View>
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
  chip: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  dupontNotice: {
    borderCurve: "continuous",
  },
  connectorWrap: {
    height: 22,
    width: "100%",
    position: "relative",
    justifyContent: "center",
    alignItems: "center",
  },
  operatorBadge: {
    position: "absolute",
    width: 18,
    height: 18,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  dupontNode: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderWidth: 1,
    borderCurve: "continuous",
    gap: 8,
  },
  dupontRight: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  twoColRow: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  dupontHalfTile: {
    flexGrow: 1,
    flexBasis: "46%",
    minWidth: 130,
    borderWidth: 1,
    borderCurve: "continuous",
    gap: 2,
  },
  dupontThirdTile: {
    flexGrow: 1,
    flexBasis: "30%",
    minWidth: 94,
    borderWidth: 1,
    borderCurve: "continuous",
    gap: 2,
  },
  historyTable: {
    minWidth: 440,
  },
  historyHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    borderBottomWidth: StyleSheet.hairlineWidth,
  },
  historyDataRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  colPeriod: { width: 66 },
  colMetric: { width: 62, textAlign: "right" },
});
