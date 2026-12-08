import React from "react";
import { StyleSheet, Text, View } from "react-native";

import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatMultipleVi,
  formatPercentPointsVi,
  formatPercentVi,
} from "@/utils/format-vn";

function readNum(obj: Readonly<Record<string, unknown>> | null | undefined, key: string): number | null {
  if (!obj) return null;
  const val = obj[key];
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

function readRecord(obj: Readonly<Record<string, unknown>> | null | undefined, key: string): Readonly<Record<string, unknown>> | null {
  if (!obj) return null;
  const val = obj[key];
  return typeof val === "object" && val !== null && !Array.isArray(val)
    ? (val as Readonly<Record<string, unknown>>)
    : null;
}

export interface StressSummaryCardProps {
  readonly reverseStressSummary?: Readonly<Record<string, unknown>> | null;
  readonly humanStressResult?: Readonly<Record<string, unknown>> | null;
}

export function StressSummaryCard({
  reverseStressSummary,
  humanStressResult,
}: StressSummaryCardProps): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();

  const revEvaluable = reverseStressSummary?.evaluable === true;
  const humanEvaluable = humanStressResult?.evaluable === true;
  if (!revEvaluable && !humanEvaluable) return null;

  const irBreakeven = readNum(reverseStressSummary, "breakeven_interest_rate_shock_bps");
  const revBreakeven = readNum(reverseStressSummary, "breakeven_revenue_shock_pct");
  const baselineIcr = readNum(readRecord(reverseStressSummary, "baseline"), "stressed_interest_coverage");
  const probeIcr = readNum(readRecord(reverseStressSummary, "standard_probe"), "stressed_interest_coverage");

  const humanIcr = readNum(humanStressResult, "stressed_interest_coverage");
  const humanRev = readNum(humanStressResult, "revenue_shock_pct");
  const humanGm = readNum(humanStressResult, "gross_margin_shock_pp");
  const humanIr = readNum(humanStressResult, "interest_rate_shock_bps");
  const humanDar = humanStressResult?.stressed_debt_at_risk === true;
  const humanNewlyDistressed = humanStressResult?.newly_distressed_under_shock === true;

  const reverseMetrics: readonly { readonly label: string; readonly value: string }[] = [
    ...(baselineIcr !== null ? [{ label: "ICR cơ sở", value: formatMultipleVi(baselineIcr, 2) }] : []),
    ...(probeIcr !== null ? [{ label: "ICR kịch bản chuẩn", value: formatMultipleVi(probeIcr, 2) }] : []),
    ...(irBreakeven !== null
      ? [
          {
            label: "Ngưỡng sốc lãi suất",
            value:
              irBreakeven === 0
                ? "0 bps (đã chạm ngưỡng)"
                : irBreakeven > 0
                  ? `+${formatIntegerVi(irBreakeven)} bps`
                  : `${formatIntegerVi(irBreakeven)} bps`,
          },
        ]
      : []),
    ...(revBreakeven !== null ? [{ label: "Ngưỡng sốc doanh thu", value: formatPercentVi(revBreakeven, { decimals: 1 }) }] : []),
  ];

  const humanShockParts = [
    humanRev !== null && humanRev !== 0 ? `DT ${formatPercentVi(humanRev, { decimals: 1, signed: true })}` : null,
    humanGm !== null && humanGm !== 0 ? `Biên gộp ${formatPercentPointsVi(humanGm, 1)}` : null,
    humanIr !== null && humanIr !== 0 ? `LS ${humanIr > 0 ? "+" : ""}${formatIntegerVi(humanIr)} bps` : null,
  ].filter((p): p is string => Boolean(p));

  return (
    <View
      testID="forensic-stress-summary-card"
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[3],
          gap: spacing[2],
        },
      ]}
    >
      <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.cardTitle.fontSize, fontWeight: "700" }}>
        Kết quả kiểm định chịu tải (IMF WP/15/216)
      </Text>

      {humanEvaluable ? (
        <View
          testID="forensic-human-stress-block"
          style={[
            styles.card,
            {
              backgroundColor: humanDar ? colors.risk.highSoft : colors.risk.lowSoft,
              borderColor: humanDar ? colors.risk.high : colors.border.default,
              borderRadius: radius.md,
              padding: spacing["2_5"],
              gap: spacing[1],
            },
          ]}
        >
          <View style={[styles.rowBetween, { gap: spacing[2] }]}>
            <Text style={{ color: humanDar ? colors.risk.high : colors.risk.low, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }}>
              Kịch bản thẩm định chuyên viên (HITL)
            </Text>
            <Text style={{ color: humanDar ? colors.risk.high : colors.risk.low, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }}>
              {humanNewlyDistressed ? "Phát sinh nợ rủi ro" : humanDar ? "Vùng nợ rủi ro" : "Trong ngưỡng chịu tải"}
            </Text>
          </View>
          {humanShockParts.length > 0 ? (
            <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
              {humanShockParts.join(" · ")}
            </Text>
          ) : null}
          {humanIcr !== null ? (
            <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoCell.fontSize, fontWeight: "700" }]}>
              {`ICR sau sốc HITL: ${formatMultipleVi(humanIcr, 2)}`}
            </Text>
          ) : null}
        </View>
      ) : null}

      {reverseMetrics.length > 0 ? (
        <View style={[styles.metricRow, { gap: spacing[2] }]}>
          {reverseMetrics.map((m) => (
            <View key={m.label} style={styles.metricCell}>
              <Text style={{ color: colors.ink.muted, fontSize: typography.scale.caption.fontSize }}>{m.label}</Text>
              <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoCell.fontSize, fontWeight: "700" }]}>
                {m.value}
              </Text>
            </View>
          ))}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { borderWidth: 1, borderCurve: "continuous" },
  rowBetween: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" },
  metricRow: { flexDirection: "row", flexWrap: "wrap" },
  metricCell: { minWidth: 120, flex: 1 },
});
