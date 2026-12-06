import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import {
  selectActiveStatementPeriod,
  type CompanyBenchmarksSummaryResponse,
  type CompanyBondSignalsResponse,
  type CompanyStatementsResponse,
  type MLScoreItem,
  type RedFlagItem,
  type SourceDrawerRequest,
  type StatementRowItem,
  type StatementType,
} from "@/api/queries/company";
import {
  NEGATIVE_EQUITY_FLAG,
  formatNegativeEquityLabel,
  sanitizeTextVi,
} from "@/compliance/legal";
import {
  ALTMAN_ZONE_LABELS_VI,
  STATEMENT_TYPE_LABELS_VI,
  formatRedFlagCodeLabelVi,
  getCatalogRatioLabelVi,
  isCatalogRatioName,
} from "@/compliance/ratio-lineage-catalog";
import {
  Button,
  ChevronRightIcon,
  EmptyState,
  ErrorRetry,
  KpiMetricTile,
  NegativeEquityNote,
  SegmentedTabs,
  SkeletonShimmer,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatNumberVi,
  formatPercentVi,
  formatRatioByTypeVi,
  formatStatementMetricValueVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";

export {
  FilingsTabPreview,
  ModelTabPreview,
  QualityTabPreview,
} from "./dossier-secondary-tabs";

const STATEMENT_TYPE_OPTIONS: readonly TabOption<StatementType>[] = [
  { key: "INCOME_STATEMENT", label: "KQKD", testID: "s08-stmt-income" },
  { key: "BALANCE_SHEET", label: "CĐKT", testID: "s08-stmt-balance" },
  { key: "CASH_FLOW", label: "LCTT", testID: "s08-stmt-cashflow" },
];

export interface OverviewTabPreviewProps {
  readonly ticker: string;
  readonly periodLabel: string;
  readonly latestMl: MLScoreItem | null;
  readonly latestRatioRow: Record<string, unknown> | null;
  readonly activeRedFlags: readonly RedFlagItem[];
  readonly bondSignals?: CompanyBondSignalsResponse;
  readonly onSelectQualityTab: () => void;
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
  readonly onOpenModelSource: (
    title: string,
    primaryLabel: string,
    primaryValue: string,
    ml: MLScoreItem,
  ) => void;
  readonly onOpenRedFlagSource: (flag: RedFlagItem) => void;
}

export function OverviewTabPreview({
  ticker,
  periodLabel,
  latestMl,
  latestRatioRow,
  activeRedFlags,
  bondSignals,
  onSelectQualityTab,
  onOpenSource,
  onOpenModelSource,
  onOpenRedFlagSource,
}: OverviewTabPreviewProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const pdVal = latestMl?.calibrated_distress_prob;
  const zVal = latestMl?.altman_z_double_prime;
  const fVal = latestMl?.piotroski_f_score;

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

  return (
    <View testID="s08-overview-panel" style={{ gap: spacing[3] }}>
      <View style={{ gap: spacing[2] }}>
        <View style={[styles.kpiRow, { gap: spacing[2] }]}>
          <KpiMetricTile
            testID="s08-kpi-1ypd"
            label="XS kiệt quệ 1Y"
            value={formatPercentVi(pdVal, { decimals: 1 })}
            subtitle={
              latestMl?.risk_tier ? `Nhóm ${latestMl.risk_tier} · Chạm xem nguồn` : "Chưa có dữ liệu"
            }
            onPress={
              latestMl
                ? () =>
                    onOpenModelSource(
                      "Xác suất kiệt quệ 1 năm (1Y PD)",
                      "Xác suất hiệu chỉnh 12 tháng",
                      formatPercentVi(pdVal, { decimals: 1 }),
                      latestMl,
                    )
                : undefined
            }
            style={styles.flexOne}
          />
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
        </View>

        <View style={[styles.kpiRow, { gap: spacing[2] }]}>
          <KpiMetricTile
            testID="s08-kpi-roe-total"
            label="ROE Tổng"
            value={roeDisplay}
            subtitle={hasRoe ? "Chạm xem công thức & SHA" : "Chưa có dữ liệu"}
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
          <KpiMetricTile
            testID="s08-kpi-fscore"
            label="Piotroski F-Score"
            value={fVal !== null && fVal !== undefined ? `${formatIntegerVi(fVal)}/9` : "—"}
            subtitle="Sức khỏe tài chính 9 tiêu chí"
            onPress={
              latestMl
                ? () =>
                    onOpenModelSource(
                      "Điểm số Piotroski F-Score",
                      "Tổng điểm 9 tiêu chí cơ bản",
                      fVal !== null && fVal !== undefined ? `${formatIntegerVi(fVal)}/9` : "—",
                      latestMl,
                    )
                : undefined
            }
            style={styles.flexOne}
          />
        </View>
      </View>

      {roeTotalFlag === NEGATIVE_EQUITY_FLAG ? (
        <NegativeEquityNote flag={roeTotalFlag} metricName="ROE Tổng" />
      ) : null}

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

        {activeRedFlags.length === 0 ? (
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
          activeRedFlags.slice(0, 3).map((flag, idx) => (
            <Pressable
              key={`${flag.flag_code}-${idx}`}
              testID={`s08-red-flag-item-${idx}`}
              onPress={() => onOpenRedFlagSource(flag)}
              accessibilityRole="button"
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

      {bondSignals ? (
        <View
          style={[
            styles.card,
            {
              backgroundColor: colors.surface.surface,
              borderColor: colors.border.default,
              borderRadius: radius.lg,
              padding: spacing.semantic.cardPadding,
              gap: spacing[1],
            },
          ]}
        >
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              fontWeight: "600",
            }}
          >
            Tín hiệu trái phiếu doanh nghiệp
          </Text>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
            }}
          >
            {bondSignals.has_outstanding_bonds
              ? `Dư nợ trái phiếu: ${formatVndBillionsVi(bondSignals.outstanding_bond_vnd, { withUnit: true })} · Đáo hạn 12T: ${formatVndBillionsVi(bondSignals.bond_maturity_12m_vnd, { withUnit: true })}`
              : "Không ghi nhận dư nợ trái phiếu doanh nghiệp lưu hành."}
          </Text>
        </View>
      ) : null}
    </View>
  );
}

export interface StatementsTabPreviewProps {
  readonly statementType: StatementType;
  readonly onChangeStatementType: (next: StatementType) => void;
  readonly scopeLabel: string;
  readonly periodLabel: string;
  readonly preferredPeriodEndDate?: string | null;
  readonly data?: CompanyStatementsResponse;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
  readonly onOpenRowSource: (row: StatementRowItem) => void;
}

export function StatementsTabPreview({
  statementType,
  onChangeStatementType,
  scopeLabel,
  periodLabel,
  preferredPeriodEndDate,
  data,
  isLoading,
  isError,
  errorMessage,
  onRetry,
  onOpenRowSource,
}: StatementsTabPreviewProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const periods = data?.periods ?? [];
  const rows = data?.rows ?? [];
  const latestPeriod = selectActiveStatementPeriod(periods, preferredPeriodEndDate);

  return (
    <View testID="s08-statements-panel" style={{ gap: spacing[3] }}>
      <SegmentedTabs
        testID="s08-statement-type-tabs"
        options={STATEMENT_TYPE_OPTIONS}
        value={statementType}
        onChange={onChangeStatementType}
      />

      {isLoading && !data ? (
        <SkeletonShimmer height={180} />
      ) : isError && !data ? (
        <ErrorRetry
          message={errorMessage ?? "Không thể tải BCTC."}
          onRetry={onRetry}
        />
      ) : rows.length === 0 ? (
        <EmptyState
          title="Chưa có dữ liệu BCTC"
          description={`Chưa ghi nhận ${STATEMENT_TYPE_LABELS_VI[statementType] ?? "báo cáo"} cho lát cắt ${scopeLabel}.`}
        />
      ) : (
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
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {`${STATEMENT_TYPE_LABELS_VI[statementType] ?? "BCTC"} · Kỳ ${latestPeriod?.label ?? periodLabel} · Chạm dòng để kiểm chứng`}
          </Text>
          {rows.slice(0, 20).map((row) => {
            const rawVal = latestPeriod
              ? row.values[latestPeriod.period_end_date]
              : null;
            return (
              <Pressable
                key={row.metric_id}
                testID={`s08-statement-row-${row.metric_id}`}
                onPress={() => onOpenRowSource(row)}
                accessibilityRole="button"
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
                      fontWeight: row.is_total ? "700" : "500",
                    }}
                  >
                    {sanitizeTextVi(row.display_name_vn, "Chỉ tiêu BCTC")}
                  </Text>
                </View>
                <Text
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.monoCell.fontSize,
                      fontWeight: "600",
                    },
                  ]}
                >
                  {formatStatementMetricValueVi(row.metric_id, rawVal)}
                </Text>
                <ChevronRightIcon size={15} color={colors.ink.subtle} />
              </Pressable>
            );
          })}
        </View>
      )}
    </View>
  );
}

export interface RatiosTabPreviewProps {
  readonly ticker: string;
  readonly data?: CompanyBenchmarksSummaryResponse;
  readonly latestRatioRow: Record<string, unknown> | null;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
}

export function RatiosTabPreview({
  ticker,
  data,
  latestRatioRow,
  isLoading,
  isError,
  errorMessage,
  onRetry,
  onOpenSource,
}: RatiosTabPreviewProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const items = data?.items ?? [];
  const summaryPeriodEndDate =
    data?.period_end_date ??
    (typeof latestRatioRow?.period_end_date === "string"
      ? latestRatioRow.period_end_date
      : undefined);

  return (
    <View testID="s08-ratios-panel" style={{ gap: spacing[3] }}>
      {isLoading && !data ? (
        <SkeletonShimmer height={180} />
      ) : isError && !data ? (
        <ErrorRetry
          message={errorMessage ?? "Không thể tải chỉ số ngành."}
          onRetry={onRetry}
        />
      ) : items.length === 0 ? (
        <EmptyState
          title="Chưa có dữ liệu tỷ số"
          description="Chưa có dữ liệu đối chiếu tỷ số ngành cho kỳ báo cáo đã chọn."
        />
      ) : (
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
          {items.map((item) => {
            const rawFlag = latestRatioRow?.[`${item.metric_name}_flag`];
            const flagStr = typeof rawFlag === "string" ? rawFlag : null;
            const negEquity = formatNegativeEquityLabel(flagStr);
            const formatted =
              negEquity ?? formatRatioByTypeVi(item.company_value, item.format_type);
            const canInspect = isCatalogRatioName(item.metric_name);
            return (
              <Pressable
                key={item.metric_name}
                testID={`s08-ratio-row-${item.metric_name}`}
                disabled={!canInspect}
                onPress={() => {
                  if (canInspect) {
                    onOpenSource({
                      kind: "ratio",
                      ratioName: item.metric_name,
                      ticker,
                      periodEndDate: summaryPeriodEndDate,
                      labelVi: item.display_name_vn,
                      displayValue: formatted,
                      formatType: item.format_type,
                    });
                  }
                }}
                accessibilityRole="button"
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
                      item.display_name_vn,
                      getCatalogRatioLabelVi(item.metric_name),
                    )}
                  </Text>
                  <Text
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                    }}
                  >
                    {`Trung vị ngành: ${formatRatioByTypeVi(item.peer_median, item.format_type)}`}
                  </Text>
                </View>
                <Text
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
                  {formatted}
                </Text>
                <ChevronRightIcon size={15} color={colors.ink.subtle} />
              </Pressable>
            );
          })}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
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
