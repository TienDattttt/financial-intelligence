import React, { useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import {
  selectActiveStatementPeriod,
  type CompanyStatementsResponse,
  type StatementPeriodItem,
  type StatementRowItem,
  type StatementType,
} from "@/api/queries/company";
import {
  formatNegativeEquityLabel,
  isTt99BridgeActive,
  sanitizeTextVi,
} from "@/compliance/legal";
import { STATEMENT_TYPE_LABELS_VI } from "@/compliance/ratio-lineage-catalog";
import {
  EmptyState,
  ErrorRetry,
  PinnedDataTable,
  ScrollablePillTabs,
  SegmentedTabs,
  SkeletonShimmer,
  TT99WarningBanner,
  type PinnedTableColumn,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatPercentVi,
  formatPeriodLabelVi,
  formatStatementMetricValueVi,
} from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";

export type StatementDisplayMode = "value" | "common_size" | "yoy" | "qoq";

const STATEMENT_TYPE_OPTIONS: readonly TabOption<StatementType>[] = [
  { key: "INCOME_STATEMENT", label: "KQKD", testID: "s09-stmt-income" },
  { key: "BALANCE_SHEET", label: "CĐKT", testID: "s09-stmt-balance" },
  { key: "CASH_FLOW", label: "LCTT", testID: "s09-stmt-cashflow" },
];

const DISPLAY_MODE_OPTIONS_QUARTER: readonly TabOption<StatementDisplayMode>[] = [
  { key: "value", label: "Tỷ đồng", testID: "s09-mode-value" },
  {
    key: "common_size",
    label: "% Tỷ trọng",
    accessibilityLabel: "Tỷ trọng phần trăm theo cơ cấu báo cáo",
    testID: "s09-mode-common-size",
  },
  {
    key: "yoy",
    label: "% YoY",
    accessibilityLabel: "Biến động phần trăm so với cùng kỳ năm trước",
    testID: "s09-mode-yoy",
  },
  {
    key: "qoq",
    label: "% QoQ",
    accessibilityLabel: "Biến động phần trăm so với kỳ trước",
    testID: "s09-mode-pct",
  },
];

const DISPLAY_MODE_OPTIONS_ANNUAL: readonly TabOption<StatementDisplayMode>[] = [
  { key: "value", label: "Tỷ đồng", testID: "s09-mode-value" },
  {
    key: "common_size",
    label: "% Tỷ trọng",
    accessibilityLabel: "Tỷ trọng phần trăm theo cơ cấu báo cáo",
    testID: "s09-mode-common-size",
  },
  {
    key: "yoy",
    label: "% YoY",
    accessibilityLabel: "Biến động phần trăm so với cùng kỳ năm trước",
    testID: "s09-mode-pct",
  },
];

const PERIOD_COL_MIN_WIDTH = 96;

export interface StatementsTabProps {
  readonly statementType: StatementType;
  readonly onChangeStatementType: (next: StatementType) => void;
  readonly scopeLabel: string;
  readonly periodLabel: string;
  readonly preferredPeriodEndDate?: string | null;
  readonly statusFlag?: string | null;
  readonly periodsLimit?: 8 | 12;
  readonly onChangePeriodsLimit?: (next: 8 | 12) => void;
  readonly data?: CompanyStatementsResponse;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
  readonly onOpenRowSource: (row: StatementRowItem) => void;
  readonly footerComponent?: React.ReactElement | null;
}

function formatStatementQoqCell(row: StatementRowItem, periodEndDate: string): string {
  const flag = row.qoq_flags?.[periodEndDate];
  const negLabel = formatNegativeEquityLabel(flag);
  if (negLabel) return negLabel;
  if (flag === "MIXED_TAXONOMY") return "Giao thời TT99";
  const pctVal = row.qoq_values?.[periodEndDate];
  if (typeof pctVal === "number" && Number.isFinite(pctVal)) {
    return formatPercentVi(pctVal, { signed: true, decimals: 1 });
  }
  return "—";
}

function formatStatementCommonSizeCell(
  row: StatementRowItem,
  periodEndDate: string,
  baseRow: StatementRowItem | undefined,
): string {
  if (row.unit === "VND_PER_SHARE" || !baseRow) return "—";
  const val = row.values[periodEndDate];
  const baseVal = baseRow.values[periodEndDate];
  if (
    typeof val === "number" &&
    Number.isFinite(val) &&
    typeof baseVal === "number" &&
    Number.isFinite(baseVal) &&
    Math.abs(baseVal) > 1e-6
  ) {
    return formatPercentVi(val / baseVal, { decimals: 1 });
  }
  return "—";
}

function formatStatementYoyCell(
  row: StatementRowItem,
  period: StatementPeriodItem,
  priorPeriod: StatementPeriodItem | undefined,
  isAnnual: boolean,
): string {
  if (priorPeriod) {
    if (
      !row.comparable_across_taxonomy &&
      period.taxonomy_version &&
      priorPeriod.taxonomy_version &&
      period.taxonomy_version !== priorPeriod.taxonomy_version
    ) {
      return "Giao thời TT99";
    }
    const curVal = row.values[period.period_end_date];
    const prevVal = row.values[priorPeriod.period_end_date];
    if (
      typeof curVal === "number" &&
      Number.isFinite(curVal) &&
      typeof prevVal === "number" &&
      Number.isFinite(prevVal) &&
      Math.abs(prevVal) > 1e-6
    ) {
      return formatPercentVi((curVal - prevVal) / Math.abs(prevVal), {
        signed: true,
        decimals: 1,
      });
    }
    return "—";
  }
  if (isAnnual) {
    return formatStatementQoqCell(row, period.period_end_date);
  }
  return "—";
}

function formatStatementDetailCell(
  row: StatementRowItem,
  periodEndDate: string,
): string {
  const valueText = formatStatementMetricValueVi(row.metric_id, row.values[periodEndDate]);
  const pctText = formatStatementQoqCell(row, periodEndDate);
  if (pctText !== "—") {
    return `${valueText} (${pctText})`;
  }
  return valueText;
}

export function StatementsTab({
  statementType,
  onChangeStatementType,
  scopeLabel,
  periodLabel,
  preferredPeriodEndDate,
  statusFlag,
  periodsLimit = 8,
  onChangePeriodsLimit,
  data,
  isLoading,
  isError,
  errorMessage,
  onRetry,
  onOpenRowSource,
  footerComponent,
}: StatementsTabProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [displayMode, setDisplayMode] = useState<StatementDisplayMode>("value");

  const isAnnual = data?.period_type === "ANNUAL";
  const effectiveDisplayMode: StatementDisplayMode =
    isAnnual && displayMode === "qoq" ? "yoy" : displayMode;

  const descendingPeriods = useMemo<readonly StatementPeriodItem[]>(() => {
    const raw = data?.periods ?? [];
    return [...raw].sort((a, b) => b.period_end_date.localeCompare(a.period_end_date));
  }, [data?.periods]);

  const sortedRows = useMemo<readonly StatementRowItem[]>(() => {
    const raw = data?.rows ?? [];
    return [...raw].sort((a, b) => a.sort_order - b.sort_order);
  }, [data?.rows]);

  const baseMetricId =
    statementType === "BALANCE_SHEET" ? "BS_TOTAL_ASSETS" : "IS_NET_REVENUE";
  const baseRow = useMemo(
    () => sortedRows.find((r) => r.metric_id === baseMetricId),
    [baseMetricId, sortedRows],
  );

  const priorYearPeriodMap = useMemo(() => {
    const map = new Map<string, StatementPeriodItem>();
    for (const p of descendingPeriods) {
      const match = descendingPeriods.find((cand) => {
        if (isAnnual) return (p.fiscal_year ?? 0) - (cand.fiscal_year ?? 0) === 1;
        return (
          (p.fiscal_year ?? 0) - (cand.fiscal_year ?? 0) === 1 &&
          p.fiscal_quarter === cand.fiscal_quarter
        );
      });
      if (match) map.set(p.period_end_date, match);
    }
    return map;
  }, [descendingPeriods, isAnnual]);

  const activePeriod = useMemo(
    () => selectActiveStatementPeriod(descendingPeriods, preferredPeriodEndDate),
    [descendingPeriods, preferredPeriodEndDate],
  );

  const tt99BridgeActive = useMemo(
    () => isTt99BridgeActive(descendingPeriods, sortedRows, statusFlag ?? null),
    [descendingPeriods, sortedRows, statusFlag],
  );

  const columns = useMemo<readonly PinnedTableColumn<StatementRowItem>[]>(
    () =>
      descendingPeriods.map((period, idx) => {
        const prevCol = idx > 0 ? descendingPeriods[idx - 1] : null;
        const isTaxonomyBoundary = Boolean(
          prevCol?.taxonomy_version &&
            period.taxonomy_version &&
            prevCol.taxonomy_version !== period.taxonomy_version,
        );
        const priorPeriod = priorYearPeriodMap.get(period.period_end_date);
        return {
          key: period.period_end_date,
          label: period.label || formatPeriodLabelVi(period.period_end_date, data?.period_type),
          minWidth: PERIOD_COL_MIN_WIDTH,
          align: "right",
          isTaxonomyBoundary,
          getNumericValue: (row) => row.values[period.period_end_date],
          renderCell: (row) => {
            if (effectiveDisplayMode === "value") {
              return formatStatementMetricValueVi(row.metric_id, row.values[period.period_end_date]);
            }
            if (effectiveDisplayMode === "common_size") {
              return formatStatementCommonSizeCell(row, period.period_end_date, baseRow);
            }
            if (effectiveDisplayMode === "yoy") {
              return formatStatementYoyCell(row, period, priorPeriod, isAnnual);
            }
            return formatStatementQoqCell(row, period.period_end_date);
          },
          formatDetailValue: (row) => formatStatementDetailCell(row, period.period_end_date),
        };
      }),
    [baseRow, data?.period_type, descendingPeriods, effectiveDisplayMode, isAnnual, priorYearPeriodMap],
  );

  const maxCellScale = typography.numericRules.dynamicType.tableCellMaxScale;
  const displayModeOptions = isAnnual
    ? DISPLAY_MODE_OPTIONS_ANNUAL
    : DISPLAY_MODE_OPTIONS_QUARTER;

  return (
    <View testID="s08-statements-panel" style={[styles.flexOne, { gap: spacing[2] }]}>
      <View style={{ gap: spacing["1_5"] }}>
        <SegmentedTabs
          testID="s09-statement-type-tabs"
          options={STATEMENT_TYPE_OPTIONS}
          value={statementType}
          onChange={onChangeStatementType}
        />

        <View style={[styles.metaRow, { gap: spacing[2] }]}>
          <Text
            numberOfLines={1}
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              flex: 1,
            }}
          >
            {`${STATEMENT_TYPE_LABELS_VI[statementType] ?? "BCTC"} · Kỳ ${activePeriod?.label ?? periodLabel}`}
          </Text>

          {onChangePeriodsLimit ? (
            <View
              testID="s09-periods-limit-toggle"
              style={[
                styles.periodsWrap,
                {
                  backgroundColor: colors.surface.surfaceMuted,
                  borderColor: colors.border.default,
                  borderRadius: radius.md,
                },
              ]}
            >
              {([8, 12] as const).map((cnt) => {
                const selected = periodsLimit === cnt;
                return (
                  <Pressable
                    key={cnt}
                    testID={`s09-periods-${cnt}`}
                    onPress={() => {
                      if (!selected) {
                        void triggerFilterToggleHaptic();
                        onChangePeriodsLimit(cnt);
                      }
                    }}
                    accessibilityRole="tab"
                    accessibilityLabel={`Hiển thị ${cnt} kỳ báo cáo gần nhất`}
                    accessibilityState={{ selected }}
                    style={[
                      styles.periodsBtn,
                      {
                        backgroundColor: selected ? colors.brand.primary : "transparent",
                        borderRadius: radius.sm,
                      },
                    ]}
                  >
                    <Text
                      style={[
                        TABULAR_NUMS_STYLE,
                        {
                          color: selected ? colors.brand.primaryForeground : colors.ink.muted,
                          fontFamily: typography.fontFamily.monoPrimary,
                          fontSize: typography.scale.caption.fontSize,
                          fontWeight: "600",
                        },
                      ]}
                    >
                      {`${cnt} kỳ`}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
          ) : null}
        </View>

        <ScrollablePillTabs
          testID="s09-display-mode-tabs"
          options={displayModeOptions}
          value={effectiveDisplayMode}
          onChange={setDisplayMode}
        />
      </View>

      <TT99WarningBanner testID="s09-tt99-warning-banner" visible={tt99BridgeActive} />

      {isLoading && !data ? (
        <ScrollView
          style={styles.flexOne}
          contentContainerStyle={{ gap: spacing[3], paddingBottom: spacing[4] }}
        >
          <SkeletonShimmer height={260} testID="s09-statements-skeleton" />
          {footerComponent}
        </ScrollView>
      ) : isError && !data ? (
        <ScrollView
          style={styles.flexOne}
          contentContainerStyle={{ gap: spacing[3], paddingBottom: spacing[4] }}
        >
          <ErrorRetry
            testID="s09-statements-error"
            message={errorMessage ?? "Không thể tải BCTC."}
            onRetry={onRetry}
          />
          {footerComponent}
        </ScrollView>
      ) : sortedRows.length === 0 || columns.length === 0 ? (
        <ScrollView
          style={styles.flexOne}
          contentContainerStyle={{ gap: spacing[3], paddingBottom: spacing[4] }}
        >
          <EmptyState
            testID="s09-statements-empty"
            title="Chưa có dữ liệu BCTC"
            description={`Chưa ghi nhận ${STATEMENT_TYPE_LABELS_VI[statementType] ?? "báo cáo"} cho lát cắt ${scopeLabel}.`}
          />
          {footerComponent}
        </ScrollView>
      ) : (
        <PinnedDataTable
          testID="s09-statements-table"
          data={sortedRows}
          keyExtractor={(row) => row.metric_id}
          pinnedColumnHeader="Chỉ tiêu BCTC"
          columns={columns}
          onRowPress={onOpenRowSource}
          rowActionLabel="Xem nguồn & kiểm chứng"
          getRowTitle={(row) => sanitizeTextVi(row.display_name_vn, "Chỉ tiêu BCTC")}
          getRowSubtitle={(row) => {
            const parts: string[] = [];
            if (row.is_total) parts.push("Chỉ tiêu tổng hợp");
            if (row.tt200_code) parts.push(`Mã TT200: ${row.tt200_code}`);
            if (!row.comparable_across_taxonomy) parts.push("Không so sánh TT99");
            return parts.length > 0 ? parts.join(" · ") : null;
          }}
          renderPinnedCell={(row) => {
            const label = sanitizeTextVi(row.display_name_vn, "Chỉ tiêu BCTC");
            return (
              <View style={{ gap: 2 }}>
                <Text
                  numberOfLines={2}
                  maxFontSizeMultiplier={maxCellScale}
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    lineHeight: typography.scale.caption.lineHeight,
                    fontWeight: row.is_total ? "700" : "500",
                  }}
                >
                  {label}
                </Text>
                {!row.comparable_across_taxonomy ? (
                  <View
                    style={[
                      styles.nonComparablePill,
                      {
                        backgroundColor: colors.risk.midSoft,
                        borderRadius: radius.sm,
                        paddingHorizontal: 4,
                        paddingVertical: 1,
                      },
                    ]}
                  >
                    <Text
                      numberOfLines={1}
                      maxFontSizeMultiplier={maxCellScale}
                      style={{
                        color: colors.risk.mid,
                        fontFamily: typography.fontFamily.sansPrimary,
                        // optical: 9.5px micro pill inside pinned table row
                        fontSize: 9.5,
                        fontWeight: "600",
                      }}
                    >
                      Lệch TT99
                    </Text>
                  </View>
                ) : null}
              </View>
            );
          }}
          ListFooterComponent={footerComponent}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1 },
  metaRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  periodsWrap: { flexDirection: "row", borderWidth: 1, padding: 2, gap: 2, borderCurve: "continuous" },
  periodsBtn: { paddingHorizontal: 8, paddingVertical: 3 },
  nonComparablePill: { alignSelf: "flex-start" },
});
