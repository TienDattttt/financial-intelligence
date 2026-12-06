import React, { useMemo, useState } from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";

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
  SegmentedTabs,
  SkeletonShimmer,
  TT99WarningBanner,
  type PinnedTableColumn,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  formatPercentVi,
  formatPeriodLabelVi,
  formatStatementMetricValueVi,
} from "@/utils/format-vn";

export type StatementDisplayMode = "value" | "pct";

const STATEMENT_TYPE_OPTIONS: readonly TabOption<StatementType>[] = [
  { key: "INCOME_STATEMENT", label: "KQKD", testID: "s09-stmt-income" },
  { key: "BALANCE_SHEET", label: "CĐKT", testID: "s09-stmt-balance" },
  { key: "CASH_FLOW", label: "LCTT", testID: "s09-stmt-cashflow" },
];

const DISPLAY_MODE_OPTIONS: readonly TabOption<StatementDisplayMode>[] = [
  { key: "value", label: "Tỷ đồng", testID: "s09-mode-value" },
  { key: "pct", label: "Biến động %", testID: "s09-mode-pct" },
];

const PERIOD_COL_MIN_WIDTH = 96;

export interface StatementsTabProps {
  readonly statementType: StatementType;
  readonly onChangeStatementType: (next: StatementType) => void;
  readonly scopeLabel: string;
  readonly periodLabel: string;
  readonly preferredPeriodEndDate?: string | null;
  readonly statusFlag?: string | null;
  readonly data?: CompanyStatementsResponse;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
  readonly onOpenRowSource: (row: StatementRowItem) => void;
  readonly footerComponent?: React.ReactElement | null;
}

function formatStatementPctCell(
  row: StatementRowItem,
  periodEndDate: string,
): string {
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

function formatStatementDetailCell(
  row: StatementRowItem,
  periodEndDate: string,
): string {
  const valueText = formatStatementMetricValueVi(
    row.metric_id,
    row.values[periodEndDate],
  );
  const pctText = formatStatementPctCell(row, periodEndDate);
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

  const descendingPeriods = useMemo<readonly StatementPeriodItem[]>(() => {
    const raw = data?.periods ?? [];
    return [...raw].sort((a, b) =>
      b.period_end_date.localeCompare(a.period_end_date),
    );
  }, [data?.periods]);

  const sortedRows = useMemo<readonly StatementRowItem[]>(() => {
    const raw = data?.rows ?? [];
    return [...raw].sort((a, b) => a.sort_order - b.sort_order);
  }, [data?.rows]);

  const activePeriod = useMemo(
    () => selectActiveStatementPeriod(descendingPeriods, preferredPeriodEndDate),
    [descendingPeriods, preferredPeriodEndDate],
  );

  // Strictly metadata-driven TT99/2025 disclosure — never checks calendar year.
  const tt99BridgeActive = useMemo(
    () => isTt99BridgeActive(descendingPeriods, sortedRows, statusFlag ?? null),
    [descendingPeriods, sortedRows, statusFlag],
  );

  const columns = useMemo<readonly PinnedTableColumn<StatementRowItem>[]>(
    () =>
      descendingPeriods.map((period) => ({
        key: period.period_end_date,
        label:
          period.label ||
          formatPeriodLabelVi(period.period_end_date, data?.period_type),
        minWidth: PERIOD_COL_MIN_WIDTH,
        align: "right",
        renderCell: (row) =>
          displayMode === "value"
            ? formatStatementMetricValueVi(row.metric_id, row.values[period.period_end_date])
            : formatStatementPctCell(row, period.period_end_date),
        formatDetailValue: (row) =>
          formatStatementDetailCell(row, period.period_end_date),
      })),
    [data?.period_type, descendingPeriods, displayMode],
  );

  const maxCellScale = typography.numericRules.dynamicType.tableCellMaxScale;

  return (
    <View testID="s08-statements-panel" style={[styles.flexOne, { gap: spacing["2_5"] }]}>
      <View style={{ gap: spacing[2] }}>
        <SegmentedTabs
          testID="s09-statement-type-tabs"
          options={STATEMENT_TYPE_OPTIONS}
          value={statementType}
          onChange={onChangeStatementType}
        />

        <View style={[styles.modeRow, { gap: spacing[2] }]}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              flex: 1,
            }}
          >
            {`${STATEMENT_TYPE_LABELS_VI[statementType] ?? "BCTC"} · Kỳ ${activePeriod?.label ?? periodLabel}`}
          </Text>
          <SegmentedTabs
            testID="s09-display-mode-tabs"
            options={DISPLAY_MODE_OPTIONS}
            value={displayMode}
            onChange={setDisplayMode}
            style={styles.modeToggle}
          />
        </View>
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
  flexOne: {
    flex: 1,
  },
  modeRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  modeToggle: {
    minWidth: 168,
  },
  nonComparablePill: {
    alignSelf: "flex-start",
  },
});
