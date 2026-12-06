import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type {
  StressIssuerItem,
  StressTestResponse,
  StressUiShocks,
} from "@/api/queries/pro-analytics";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  AlertTriangleIcon,
  Button,
  ChevronRightIcon,
  KpiMetricTile,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentPointsVi,
  formatPercentVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";

export interface PinnedScenarioA {
  readonly label: string;
  readonly shocks: StressUiShocks;
  readonly response: StressTestResponse;
}

export function Bulkhead503Banner({
  onRetry,
  retrying,
}: {
  readonly onRetry: () => void;
  readonly retrying: boolean;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  return (
    <View
      testID="s20-bulkhead-503-banner"
      accessibilityRole="alert"
      style={[
        styles.bannerCard,
        {
          backgroundColor: colors.risk.midSoft,
          borderColor: colors.risk.mid,
          borderRadius: radius.md,
          padding: spacing[3],
          gap: spacing[2],
        },
      ]}
    >
      <View style={[styles.bannerRow, { gap: spacing[2] }]}>
        <AlertTriangleIcon size={18} color={colors.risk.mid} />
        <View style={styles.flexOne}>
          <Text
            style={{
              color: colors.risk.mid,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              lineHeight: typography.scale.label.lineHeight,
              fontWeight: "700",
            }}
          >
            Máy chủ mô phỏng đang quá tải (HTTP 503)
          </Text>
          <Text
            selectable
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              lineHeight: typography.scale.bodyCompact.lineHeight,
              marginTop: 2,
            }}
          >
            Hàng đợi tính toán stress-test đã đầy tạm thời (giới hạn 4 luồng đồng thời). Các kết quả gần nhất vẫn được giữ nguyên; vui lòng thử lại sau giây lát.
          </Text>
        </View>
      </View>
      <Button
        testID="s20-bulkhead-503-retry"
        title="Thử chạy lại mô phỏng"
        variant="secondary"
        size="sm"
        loading={retrying}
        onPress={onRetry}
      />
    </View>
  );
}

export function StressMarketSummaryCard({
  result,
  isFetching,
}: {
  readonly result: StressTestResponse;
  readonly isFetching: boolean;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const deltaDar = result.stressed_debt_at_risk_pct - result.baseline_debt_at_risk_pct;
  const newlyCount = result.total_newly_distressed ?? result.newly_distressed_count;

  return (
    <View
      testID="s20-stress-summary"
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[3],
          gap: spacing["2_5"],
        },
      ]}
    >
      <View style={[styles.headerRow, { gap: spacing[2] }]}>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            lineHeight: typography.scale.sectionTitle.lineHeight,
            fontWeight: "700",
            flex: 1,
          }}
        >
          Tác động toàn thị trường
        </Text>
        <Text
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: isFetching ? colors.brand.accentInk : colors.ink.muted,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "600",
            },
          ]}
        >
          {isFetching
            ? "Đang tính lại..."
            : `${formatIntegerVi(result.total_issuers_evaluated)} DN`}
        </Text>
      </View>

      <View style={[styles.kpiGrid, { gap: spacing[2] }]}>
        <KpiMetricTile
          label="Nợ rủi ro cơ sở"
          value={formatPercentVi(result.baseline_debt_at_risk_pct, { decimals: 1 })}
          subtitle={`Tổng nợ ${formatVndBillionsVi(result.total_debt_sum, { decimals: 0, withUnit: true })}`}
          style={styles.kpiTileHalf}
        />
        <KpiMetricTile
          label="Nợ rủi ro sau sốc"
          value={formatPercentVi(result.stressed_debt_at_risk_pct, { decimals: 1 })}
          deltaText={formatPercentPointsVi(deltaDar, 1)}
          deltaTone={deltaDar > 0.001 ? "high" : "low"}
          style={styles.kpiTileHalf}
        />
      </View>

      <View style={[styles.kpiGrid, { gap: spacing[2] }]}>
        <KpiMetricTile
          label="DN mới vượt ngưỡng ICR < 1"
          value={`${formatIntegerVi(newlyCount)} DN`}
          deltaTone={newlyCount > 0 ? "mid" : "low"}
          style={styles.kpiTileHalf}
        />
        <KpiMetricTile
          label="DN công bố nợ ngoại tệ"
          value={`${formatIntegerVi(result.fx_disclosed_issuers_count)} DN`}
          subtitle={`FX ${formatPercentVi(result.fx_depreciation_pct, { signed: true, decimals: 1 })}`}
          style={styles.kpiTileHalf}
        />
      </View>
    </View>
  );
}

export function ScenarioCompareCard({
  pinnedA,
  currentB,
  currentShocks,
  onUnpin,
}: {
  readonly pinnedA: PinnedScenarioA;
  readonly currentB: StressTestResponse;
  readonly currentShocks: StressUiShocks;
  readonly onUnpin: () => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const darDelta =
    currentB.stressed_debt_at_risk_pct - pinnedA.response.stressed_debt_at_risk_pct;
  const newlyA =
    pinnedA.response.total_newly_distressed ?? pinnedA.response.newly_distressed_count;
  const newlyB = currentB.total_newly_distressed ?? currentB.newly_distressed_count;
  const newlyDelta = newlyB - newlyA;

  const darDeltaColor =
    darDelta > 0.0005
      ? colors.risk.high
      : darDelta < -0.0005
        ? colors.risk.low
        : colors.ink.muted;
  const newlyDeltaColor =
    newlyDelta > 0 ? colors.risk.high : newlyDelta < 0 ? colors.risk.low : colors.ink.muted;

  return (
    <View
      testID="s20-scenario-diff-card"
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.brand.accentInk,
          borderRadius: radius.lg,
          padding: spacing[3],
          gap: spacing[2],
        },
      ]}
    >
      <View style={[styles.headerRow, { gap: spacing[2] }]}>
        <View style={styles.flexOne}>
          <Text
            style={{
              color: colors.brand.accentInk,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              fontWeight: "700",
            }}
          >
            Đối chiếu Kịch bản A vs Kịch bản B
          </Text>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              marginTop: 2,
            }}
          >
            {`A: DT ${pinnedA.shocks.revenuePct}% · LS ${pinnedA.shocks.interestRateBps} bps  |  B: DT ${currentShocks.revenuePct}% · LS ${currentShocks.interestRateBps} bps`}
          </Text>
        </View>
        <Button
          testID="s20-unpin-scenario-a-btn"
          title="Bỏ ghim A"
          variant="ghost"
          size="sm"
          onPress={onUnpin}
        />
      </View>

      <View
        style={[
          styles.diffTable,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderColor: colors.border.default,
            borderRadius: radius.md,
            padding: spacing["2_5"],
            gap: spacing[2],
          },
        ]}
      >
        <View style={styles.diffRow}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              flex: 1,
            }}
          >
            Nợ rủi ro (A → B)
          </Text>
          <Text
            selectable
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                fontWeight: "600",
              },
            ]}
          >
            {`${formatPercentVi(pinnedA.response.stressed_debt_at_risk_pct, { decimals: 1 })} → ${formatPercentVi(currentB.stressed_debt_at_risk_pct, { decimals: 1 })}`}
          </Text>
          <Text
            selectable
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: darDeltaColor,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                fontWeight: "700",
                minWidth: 82,
                textAlign: "right",
              },
            ]}
          >
            {formatPercentPointsVi(darDelta, 1)}
          </Text>
        </View>

        <View style={styles.diffRow}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              flex: 1,
            }}
          >
            DN mới vượt ngưỡng (A → B)
          </Text>
          <Text
            selectable
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                fontWeight: "600",
              },
            ]}
          >
            {`${formatIntegerVi(newlyA)} → ${formatIntegerVi(newlyB)} DN`}
          </Text>
          <Text
            selectable
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: newlyDeltaColor,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                fontWeight: "700",
                minWidth: 82,
                textAlign: "right",
              },
            ]}
          >
            {newlyDelta > 0
              ? `+${formatIntegerVi(newlyDelta)}`
              : formatIntegerVi(newlyDelta)}
          </Text>
        </View>
      </View>
    </View>
  );
}

export function StressIssuerRowCard({
  item,
  pinnedScenarioA,
  onPressTicker,
}: {
  readonly item: StressIssuerItem;
  readonly pinnedScenarioA: PinnedScenarioA | null;
  readonly onPressTicker: (ticker: string) => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const baseIcr = item.interest_coverage ?? null;
  const stressedIcr = item.stressed_interest_coverage ?? null;
  const scenarioAIcr =
    item.scenario_a_icr ??
    (pinnedScenarioA ? pinnedScenarioA.response.issuer_icrs?.[item.ticker] ?? null : null);

  const deltaVsA =
    scenarioAIcr !== null &&
    stressedIcr !== null &&
    Number.isFinite(scenarioAIcr) &&
    Number.isFinite(stressedIcr)
      ? stressedIcr - scenarioAIcr
      : null;

  const isNewlyDistressed = Boolean(item.newly_distressed_under_shock);
  const icrColor =
    stressedIcr !== null && stressedIcr < 1
      ? colors.risk.high
      : isNewlyDistressed
        ? colors.risk.mid
        : colors.ink.primary;

  return (
    <Pressable
      testID={`s20-issuer-row-${item.ticker}`}
      onPress={() => onPressTicker(item.ticker)}
      accessibilityRole="button"
      accessibilityLabel={`Mở hồ sơ doanh nghiệp ${item.ticker}`}
      style={({ pressed }) => [
        styles.issuerCard,
        {
          backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
          borderColor: isNewlyDistressed ? colors.risk.high : colors.border.default,
          borderRadius: radius.md,
          padding: spacing[3],
          gap: spacing["1_5"],
        },
      ]}
    >
      <View style={[styles.headerRow, { gap: spacing[2] }]}>
        <Text
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: colors.brand.accentInk,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              fontWeight: "700",
            },
          ]}
        >
          {item.ticker}
        </Text>
        <Text
          numberOfLines={1}
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.bodyCompact.fontSize,
            fontWeight: "600",
            flex: 1,
          }}
        >
          {sanitizeTextVi(item.company_name_vn, item.ticker)}
        </Text>
        {isNewlyDistressed ? (
          <View
            style={[
              styles.badge,
              {
                backgroundColor: colors.risk.highSoft,
                borderRadius: radius.sm,
                paddingHorizontal: spacing["1_5"],
                paddingVertical: 2,
              },
            ]}
          >
            <Text
              style={{
                color: colors.risk.high,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "700",
              }}
            >
              Mới vượt ngưỡng
            </Text>
          </View>
        ) : null}
        <ChevronRightIcon size={16} color={colors.ink.subtle} />
      </View>

      <View style={[styles.metricsRow, { gap: spacing[3] }]}>
        <View style={styles.metricCell}>
          <Text
            style={{
              color: colors.ink.subtle,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            ICR cơ sở
          </Text>
          <Text
            selectable
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                fontWeight: "600",
              },
            ]}
          >
            {formatMultipleVi(baseIcr, 2)}
          </Text>
        </View>

        <View style={styles.metricCell}>
          <Text
            style={{
              color: colors.ink.subtle,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {pinnedScenarioA ? "ICR Kịch bản B" : "ICR sau sốc"}
          </Text>
          <Text
            selectable
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: icrColor,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                fontWeight: "700",
              },
            ]}
          >
            {formatMultipleVi(stressedIcr, 2)}
          </Text>
        </View>

        {pinnedScenarioA ? (
          <View style={styles.metricCell}>
            <Text
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              ICR A / Δ(B−A)
            </Text>
            <Text
              selectable
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color:
                    deltaVsA !== null && deltaVsA < 0
                      ? colors.risk.high
                      : colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.bodyCompact.fontSize,
                  fontWeight: "600",
                },
              ]}
            >
              {`${formatMultipleVi(scenarioAIcr, 2)} (${
                deltaVsA !== null
                  ? `${deltaVsA > 0 ? "+" : ""}${formatNumberVi(deltaVsA, 2)}×`
                  : "—"
              })`}
            </Text>
          </View>
        ) : (
          <View style={styles.metricCell}>
            <Text
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              Tổng nợ
            </Text>
            <Text
              selectable
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.bodyCompact.fontSize,
                  fontWeight: "600",
                },
              ]}
            >
              {formatVndBillionsVi(item.total_debt, { decimals: 0, withUnit: true })}
            </Text>
          </View>
        )}
      </View>

      <Text
        numberOfLines={1}
        style={{
          color: colors.ink.muted,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.caption.fontSize,
        }}
      >
        {`${sanitizeTextVi(item.icb_name_level2, "Ngành")} · ${
          item.fx_coverage_status === "REPORTED"
            ? "Có công bố nợ ngoại tệ"
            : "Chưa thuyết minh nợ ngoại tệ"
        }`}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
    minWidth: 0,
  },
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  bannerCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  bannerRow: {
    flexDirection: "row",
    alignItems: "flex-start",
  },
  headerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  kpiGrid: {
    flexDirection: "row",
  },
  kpiTileHalf: {
    flex: 1,
    minWidth: 0,
  },
  diffTable: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  diffRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
  },
  issuerCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  badge: {
    borderCurve: "continuous",
  },
  metricsRow: {
    flexDirection: "row",
    justifyContent: "space-between",
  },
  metricCell: {
    flex: 1,
    minWidth: 0,
  },
});
