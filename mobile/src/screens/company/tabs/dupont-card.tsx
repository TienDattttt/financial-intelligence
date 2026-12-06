import React, { useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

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
  TABULAR_NUMS_STYLE,
  formatMultipleVi,
  formatPercentVi,
  formatPeriodLabelVi,
} from "@/utils/format-vn";

export type DuPontPoint = CompanyProfileResponse["dupont_series"][number];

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

  const tileStyle = (pressed: boolean) => ({
    backgroundColor: pressed
      ? colors.surface.surfaceHover
      : colors.surface.surfaceMuted,
    borderColor: colors.border.default,
    borderRadius: radius.md,
    padding: spacing[2],
  });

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
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            fontWeight: "600",
            flex: 1,
          }}
        >
          Phân tách ROE DuPont (5 nhân tố)
        </Text>
        {activeDupont ? (
          <Text
            maxFontSizeMultiplier={1.5}
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "600",
            }}
          >
            {formatPeriodLabelVi(activeDupont.period_end_date, periodType)}
          </Text>
        ) : null}
      </View>

      {sortedDupont.length > 1 ? (
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={{ gap: spacing["1_5"] }}
        >
          {sortedDupont.slice(0, 6).map((dp) => {
            const selected = dp.period_end_date === activeDupont?.period_end_date;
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
      ) : (
        <View style={{ gap: spacing[2] }}>
          {activeDupont.dupont_valid_flag === false ? (
            <View
              style={[
                styles.dupontNotice,
                {
                  backgroundColor: colors.risk.midSoft,
                  borderColor: colors.border.default,
                  borderRadius: radius.md,
                  padding: spacing[2],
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

          <Pressable
            testID="s10-dupont-roe"
            onPress={() =>
              openCatalogRatio("roe_total", roeDupontDisplay, dupontDate, "ROE Tổng", "PERCENT")
            }
            accessibilityRole="button"
            accessibilityLabel={`ROE Tổng (VCSH bình quân): ${roeDupontDisplay}`}
            style={({ pressed }) => [
              styles.dupontNode,
              {
                backgroundColor: pressed
                  ? colors.surface.surfaceHover
                  : colors.brand.accentSoft,
                borderColor: colors.brand.accentInk,
                borderRadius: radius.md,
                padding: spacing["2_5"],
              },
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
                = Biên LN ròng × Vòng quay TS × Đòn bẩy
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

          <View style={[styles.twoColRow, { gap: spacing[2] }]}>
            <Pressable
              testID="s10-dupont-roa"
              onPress={() =>
                openCatalogRatio(
                  "roa",
                  formatPercentVi(roaVal, { decimals: 1 }),
                  dupontDate,
                  "ROA",
                  "PERCENT",
                )
              }
              accessibilityRole="button"
              accessibilityLabel={`ROA: ${formatPercentVi(roaVal, { decimals: 1 })}`}
              style={({ pressed }) => [styles.dupontHalfTile, tileStyle(pressed)]}
            >
              <Text
                maxFontSizeMultiplier={1.5}
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                }}
              >
                ROA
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
                {formatPercentVi(roaVal, { decimals: 1 })}
              </Text>
            </Pressable>

            <Pressable
              testID="s10-dupont-leverage"
              onPress={() =>
                openDirectProvenance(
                  "Hệ số đòn bẩy tài chính (DuPont)",
                  "Tổng tài sản / VCSH bình quân",
                  formatMultipleVi(activeDupont.equity_multiplier_total, 2),
                  "Tổng tài sản bình quân / Vốn chủ sở hữu bình quân",
                  dupontDate,
                  activeDupont.taxonomy_version,
                )
              }
              accessibilityRole="button"
              accessibilityLabel={`Đòn bẩy tài chính (TS/VCSH): ${formatMultipleVi(activeDupont.equity_multiplier_total, 2)}`}
              style={({ pressed }) => [styles.dupontHalfTile, tileStyle(pressed)]}
            >
              <Text
                maxFontSizeMultiplier={1.5}
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                }}
              >
                Đòn bẩy (TS / VCSH)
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
                {formatMultipleVi(activeDupont.equity_multiplier_total, 2)}
              </Text>
            </Pressable>
          </View>

          <View style={[styles.twoColRow, { gap: spacing[2] }]}>
            <Pressable
              testID="s10-dupont-net-margin"
              onPress={() =>
                openCatalogRatio(
                  "net_profit_margin",
                  formatPercentVi(netMarginVal, { decimals: 1 }),
                  dupontDate,
                  "Biên lợi nhuận ròng",
                  "PERCENT",
                )
              }
              accessibilityRole="button"
              accessibilityLabel={`Biên lợi nhuận ròng: ${formatPercentVi(netMarginVal, { decimals: 1 })}`}
              style={({ pressed }) => [styles.dupontHalfTile, tileStyle(pressed)]}
            >
              <Text
                maxFontSizeMultiplier={1.5}
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                }}
              >
                Biên lợi nhuận ròng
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
                {formatPercentVi(netMarginVal, { decimals: 1 })}
              </Text>
            </Pressable>

            <Pressable
              testID="s10-dupont-asset-turnover"
              onPress={() =>
                openCatalogRatio(
                  "asset_turnover",
                  formatMultipleVi(activeDupont.asset_turnover, 2),
                  dupontDate,
                  "Vòng quay tổng tài sản",
                  "MULTIPLE",
                )
              }
              accessibilityRole="button"
              accessibilityLabel={`Vòng quay tổng tài sản: ${formatMultipleVi(activeDupont.asset_turnover, 2)}`}
              style={({ pressed }) => [styles.dupontHalfTile, tileStyle(pressed)]}
            >
              <Text
                maxFontSizeMultiplier={1.5}
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                }}
              >
                Vòng quay tài sản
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
                {formatMultipleVi(activeDupont.asset_turnover, 2)}
              </Text>
            </Pressable>
          </View>

          <View style={[styles.twoColRow, { gap: spacing[2] }]}>
            <Pressable
              testID="s10-dupont-tax-burden"
              onPress={() =>
                openDirectProvenance(
                  "Gánh nặng thuế (DuPont)",
                  "LNST / Lợi nhuận trước thuế",
                  formatPercentVi(activeDupont.tax_burden, { decimals: 1 }),
                  "Lợi nhuận sau thuế TNDN / Tổng lợi nhuận kế toán trước thuế",
                  dupontDate,
                  activeDupont.taxonomy_version,
                )
              }
              accessibilityRole="button"
              accessibilityLabel={`Gánh nặng thuế: ${formatPercentVi(activeDupont.tax_burden, { decimals: 1 })}`}
              style={({ pressed }) => [styles.dupontThirdTile, tileStyle(pressed)]}
            >
              <Text
                maxFontSizeMultiplier={1.5}
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                }}
              >
                Gánh nặng thuế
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
                {formatPercentVi(activeDupont.tax_burden, { decimals: 1 })}
              </Text>
            </Pressable>

            <Pressable
              testID="s10-dupont-interest-burden"
              onPress={() =>
                openDirectProvenance(
                  "Gánh nặng lãi vay (DuPont)",
                  "Lợi nhuận trước thuế / EBIT",
                  formatPercentVi(activeDupont.interest_burden, { decimals: 1 }),
                  "Tổng lợi nhuận kế toán trước thuế / Lợi nhuận trước lãi vay và thuế",
                  dupontDate,
                  activeDupont.taxonomy_version,
                )
              }
              accessibilityRole="button"
              accessibilityLabel={`Gánh nặng lãi vay: ${formatPercentVi(activeDupont.interest_burden, { decimals: 1 })}`}
              style={({ pressed }) => [styles.dupontThirdTile, tileStyle(pressed)]}
            >
              <Text
                maxFontSizeMultiplier={1.5}
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                }}
              >
                Gánh nặng lãi vay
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
                {formatPercentVi(activeDupont.interest_burden, { decimals: 1 })}
              </Text>
            </Pressable>

            <Pressable
              testID="s10-dupont-ebit-margin"
              onPress={() =>
                openCatalogRatio(
                  "ebit_margin",
                  formatPercentVi(activeDupont.ebit_margin, { decimals: 1 }),
                  dupontDate,
                  "Biên EBIT",
                  "PERCENT",
                )
              }
              accessibilityRole="button"
              accessibilityLabel={`Biên EBIT: ${formatPercentVi(activeDupont.ebit_margin, { decimals: 1 })}`}
              style={({ pressed }) => [styles.dupontThirdTile, tileStyle(pressed)]}
            >
              <Text
                maxFontSizeMultiplier={1.5}
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                }}
              >
                Biên EBIT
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
                {formatPercentVi(activeDupont.ebit_margin, { decimals: 1 })}
              </Text>
            </Pressable>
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
  chip: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  dupontNotice: {
    borderWidth: 1,
    borderCurve: "continuous",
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
    minWidth: 96,
    borderWidth: 1,
    borderCurve: "continuous",
    gap: 2,
  },
});
