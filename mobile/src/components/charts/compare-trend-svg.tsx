import React, { useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Line, Polyline, Text as SvgText } from "react-native-svg";

import type { CompareCompanyBundle } from "@/api/queries/pro-analytics";
import { formatNegativeEquityLabel } from "@/compliance/legal";
import type { PeriodType } from "@/context/global-context";
import { isExcludedCorporateEntity, resolveRatioFlag } from "@/screens/company/company-dossier-utils";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatCompactPeriodVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentVi,
  formatPeriodLabelVi,
} from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";

export type CompareTrendMetricKey =
  | "calibrated_distress_prob"
  | "altman_z_double_prime"
  | "roe_total"
  | "ebit_margin"
  | "debt_to_equity"
  | "interest_coverage"
  | "current_ratio"
  | "ocf_to_net_income";

export interface CompareTrendMetricDef {
  readonly key: CompareTrendMetricKey;
  readonly label: string;
  readonly isMl: boolean;
  readonly format: "PERCENT" | "NUMBER" | "MULTIPLE";
}

export const COMPARE_TREND_METRICS: readonly CompareTrendMetricDef[] = [
  { key: "calibrated_distress_prob", label: "1Y PD", isMl: true, format: "PERCENT" },
  { key: "altman_z_double_prime", label: "Altman Z″", isMl: true, format: "NUMBER" },
  { key: "roe_total", label: "ROE", isMl: false, format: "PERCENT" },
  { key: "ebit_margin", label: "Biên EBIT", isMl: false, format: "PERCENT" },
  { key: "debt_to_equity", label: "Nợ/VCSH", isMl: false, format: "MULTIPLE" },
  { key: "interest_coverage", label: "ICR", isMl: false, format: "MULTIPLE" },
  { key: "current_ratio", label: "TT hiện hành", isMl: false, format: "MULTIPLE" },
  { key: "ocf_to_net_income", label: "CFO/LNST", isMl: false, format: "MULTIPLE" },
];

export interface CompareTrendSvgProps {
  readonly entries: readonly CompareCompanyBundle[];
  readonly periodType: PeriodType;
  readonly periodEndDate: string | null;
  readonly seriesColors?: readonly string[];
  readonly initialMetric?: CompareTrendMetricKey;
  readonly testID?: string;
}

const FALLBACK_WIDTH = 320;
const CHART_HEIGHT = 184;
const PAD_LEFT = 42;
const PAD_RIGHT = 12;
const PAD_TOP = 12;
const PAD_BOTTOM = 24;

function formatTrendVal(val: number | null, fmt: CompareTrendMetricDef["format"], flag?: string | null): string {
  const neg = formatNegativeEquityLabel(flag);
  if (neg) return neg;
  if (val === null || !Number.isFinite(val)) return "—";
  if (fmt === "PERCENT") return formatPercentVi(val, { decimals: 1 });
  return fmt === "MULTIPLE" ? formatMultipleVi(val, 2) : formatNumberVi(val, 2);
}

function formatAxisTick(val: number, fmt: CompareTrendMetricDef["format"]): string {
  if (!Number.isFinite(val)) return "";
  if (fmt === "PERCENT") return formatPercentVi(val, { decimals: 0 });
  return fmt === "MULTIPLE" ? formatMultipleVi(val, 1) : formatNumberVi(val, 1);
}

function toPeriodKey(periodEnd: string, periodType: PeriodType, fiscalYear?: unknown): string {
  if (periodType !== "ANNUAL") return periodEnd.slice(0, 10);
  if (typeof fiscalYear === "number" && Number.isFinite(fiscalYear)) return `${Math.trunc(fiscalYear)}-12-31`;
  return `${periodEnd.slice(0, 4)}-12-31`;
}

export function CompareTrendSvg({
  entries,
  periodType,
  periodEndDate,
  seriesColors,
  initialMetric = "calibrated_distress_prob",
  testID = "s19-trend-chart",
}: CompareTrendSvgProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [metricKey, setMetricKey] = useState<CompareTrendMetricKey>(initialMetric);
  const [canvasWidth, setCanvasWidth] = useState<number>(FALLBACK_WIDTH);
  const [selectedIdx, setSelectedIdx] = useState<number | null>(null);

  const metricDef = useMemo(
    () => COMPARE_TREND_METRICS.find((m) => m.key === metricKey) ?? COMPARE_TREND_METRICS[0],
    [metricKey],
  );

  const palette = useMemo<readonly string[]>(
    () =>
      seriesColors?.length
        ? seriesColors
        : [colors.brand.accentInk, colors.market.up, colors.quintile.q2, colors.risk.high, colors.risk.mid],
    [colors, seriesColors],
  );

  const eligibleEntries = useMemo(
    () =>
      entries
        .slice(0, 5)
        .map((entry, idx) => ({ entry, color: palette[idx % palette.length] }))
        .filter(({ entry }) => !isExcludedCorporateEntity(entry.ticker, entry.profileQuery.data)),
    [entries, palette],
  );

  const dataset = useMemo(() => {
    const periodSet = new Set<string>();
    const perTicker = new Map<string, Map<string, { val: number | null; flag: string | null }>>();
    const maxBound = periodEndDate ? toPeriodKey(periodEndDate, periodType) : null;

    for (const { entry } of eligibleEntries) {
      const profile = entry.profileQuery.data;
      const map = new Map<string, { val: number | null; flag: string | null }>();
      if (profile && metricDef.isMl) {
        for (const row of profile.ml_scores) {
          if (!row.period_end_date) continue;
          const key = toPeriodKey(row.period_end_date, periodType);
          if (maxBound && key > maxBound) continue;
          periodSet.add(key);
          const raw = metricDef.key === "altman_z_double_prime" ? row.altman_z_double_prime : row.calibrated_distress_prob;
          map.set(key, { val: typeof raw === "number" && Number.isFinite(raw) ? raw : null, flag: null });
        }
      } else if (profile) {
        for (const row of profile.ratios_table) {
          const rawDate = typeof row.period_end_date === "string" ? row.period_end_date : "";
          if (!rawDate) continue;
          const key = toPeriodKey(rawDate, periodType, row.fiscal_year);
          if (maxBound && key > maxBound) continue;
          periodSet.add(key);
          const raw = row[metricDef.key];
          map.set(key, {
            val: typeof raw === "number" && Number.isFinite(raw) ? raw : null,
            flag: resolveRatioFlag(row, metricDef.key),
          });
        }
      }
      perTicker.set(entry.ticker, map);
    }

    const periods = Array.from(periodSet).sort().slice(-12);
    const series = eligibleEntries.map(({ entry, color }) => {
      const map = perTicker.get(entry.ticker);
      return { ticker: entry.ticker, color, points: periods.map((p) => map?.get(p) ?? { val: null, flag: null }) };
    });

    const finiteValues = series.flatMap((s) => s.points.map((pt) => pt.val).filter((v): v is number => v !== null));
    const rawMin = finiteValues.length > 0 ? Math.min(...finiteValues) : 0;
    const rawMax = finiteValues.length > 0 ? Math.max(...finiteValues) : 1;
    const pad = Math.abs(rawMax - rawMin) < 1e-9 ? Math.max(Math.abs(rawMin) * 0.15, 0.1) : (rawMax - rawMin) * 0.1;
    const minVal = metricDef.key === "calibrated_distress_prob" ? Math.max(0, rawMin - pad) : rawMin - pad;
    return { periods, series, minVal, maxVal: rawMax + pad, hasData: finiteValues.length > 0 };
  }, [eligibleEntries, metricDef, periodEndDate, periodType]);

  const count = dataset.periods.length;
  const activeIdx = count === 0 ? -1 : selectedIdx !== null && selectedIdx < count ? selectedIdx : count - 1;
  const handleLayout = (e: LayoutChangeEvent) => {
    const nextW = Math.floor(e.nativeEvent.layout.width);
    if (nextW > 100 && Math.abs(nextW - canvasWidth) >= 2) setCanvasWidth(nextW);
  };

  const safeWidth = Number.isFinite(canvasWidth) && canvasWidth > 120 ? canvasWidth : FALLBACK_WIDTH;
  const plotW = Math.max(60, safeWidth - PAD_LEFT - PAD_RIGHT);
  const plotH = CHART_HEIGHT - PAD_TOP - PAD_BOTTOM;
  const xForIdx = (idx: number) =>
    count <= 1 ? PAD_LEFT + plotW / 2 : Number((PAD_LEFT + (idx / (count - 1)) * plotW).toFixed(2));
  const yForVal = (val: number) =>
    Number((PAD_TOP + (1 - (val - dataset.minVal) / Math.max(1e-9, dataset.maxVal - dataset.minVal)) * plotH).toFixed(2));

  const activePeriod = activeIdx >= 0 ? dataset.periods[activeIdx] : null;
  const yTicks = [0, 0.5, 1].map((t) => dataset.minVal + t * (dataset.maxVal - dataset.minVal));
  const xLabelIndices =
    count <= 1 ? [0] : count <= 4 ? dataset.periods.map((_, i) => i) : [0, Math.floor((count - 1) / 2), count - 1];
  const captionSize = typography.scale.caption.fontSize;

  return (
    <View testID={testID} style={{ gap: spacing[2] }}>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: spacing["1_5"] }}>
        {COMPARE_TREND_METRICS.map((m) => {
          const isSelected = m.key === metricKey;
          return (
            <Pressable
              key={m.key}
              testID={`${testID}-metric-${m.key}`}
              onPress={() => {
                if (!isSelected) {
                  void triggerFilterToggleHaptic();
                  setMetricKey(m.key);
                }
              }}
              accessibilityRole="tab"
              accessibilityLabel={`Chọn chỉ tiêu xu hướng ${m.label}`}
              accessibilityState={{ selected: isSelected }}
              style={[
                styles.metricPill,
                {
                  backgroundColor: isSelected ? colors.brand.accentSoft : colors.surface.surfaceMuted,
                  borderColor: isSelected ? colors.brand.accentInk : colors.border.default,
                  borderRadius: radius.pill,
                  paddingHorizontal: spacing["2_5"],
                },
              ]}
            >
              <Text
                style={{
                  color: isSelected ? colors.brand.accentInk : colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: captionSize,
                  fontWeight: isSelected ? "700" : "600",
                }}
              >
                {m.label}
              </Text>
            </Pressable>
          );
        })}
      </ScrollView>

      {!dataset.hasData || count === 0 ? (
        <View
          testID={`${testID}-empty`}
          style={[
            styles.box,
            { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing[3] },
          ]}
        >
          <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, textAlign: "center" }}>
            {`Chưa có chuỗi lịch sử cho chỉ tiêu ${metricDef.label}.`}
          </Text>
        </View>
      ) : (
        <>
          <View
            testID={`${testID}-hud`}
            style={[
              styles.box,
              {
                backgroundColor: colors.surface.surfaceMuted,
                borderColor: colors.border.default,
                borderRadius: radius.md,
                paddingHorizontal: spacing["2_5"],
                paddingVertical: spacing["1_5"],
                gap: spacing["1_5"],
              },
            ]}
          >
            <Text
              style={[
                TABULAR_NUMS_STYLE,
                { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" },
              ]}
            >
              {`${formatPeriodLabelVi(activePeriod, periodType)} · Chạm biểu đồ để xem từng kỳ`}
            </Text>
            <View style={[styles.hudValuesRow, { gap: spacing[2] }]}>
              {dataset.series.map((s) => {
                const pt = activeIdx >= 0 ? s.points[activeIdx] : undefined;
                return (
                  <View key={s.ticker} style={styles.hudChip}>
                    <View style={[styles.dot, { backgroundColor: s.color, borderRadius: radius.pill }]} />
                    <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "600" }}>
                      {s.ticker}
                    </Text>
                    <Text
                      selectable
                      style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" }]}
                    >
                      {formatTrendVal(pt?.val ?? null, metricDef.format, pt?.flag)}
                    </Text>
                  </View>
                );
              })}
            </View>
          </View>

          <View onLayout={handleLayout} style={styles.chartWrap}>
            <Svg testID={`${testID}-svg`} width={safeWidth} height={CHART_HEIGHT} viewBox={`0 0 ${safeWidth} ${CHART_HEIGHT}`}>
              {yTicks.map((tickVal, idx) => {
                const y = yForVal(tickVal);
                return (
                  <React.Fragment key={idx}>
                    <Line x1={PAD_LEFT} y1={y} x2={safeWidth - PAD_RIGHT} y2={y} stroke={colors.border.chartSplitLine} strokeWidth={1} strokeDasharray={idx === 0 ? undefined : "3 3"} />
                    <SvgText x={PAD_LEFT - 5} y={y + 3} fill={colors.ink.subtle} fontSize={9} textAnchor="end">
                      {formatAxisTick(tickVal, metricDef.format)}
                    </SvgText>
                  </React.Fragment>
                );
              })}
              {activeIdx >= 0 ? (
                <Line x1={xForIdx(activeIdx)} y1={PAD_TOP} x2={xForIdx(activeIdx)} y2={CHART_HEIGHT - PAD_BOTTOM} stroke={colors.border.strong} strokeWidth={1.2} strokeDasharray="3 3" />
              ) : null}
              {dataset.series.map((s) => {
                const segments: string[][] = [];
                let curr: string[] = [];
                s.points.forEach((pt, idx) => {
                  if (pt.val !== null) curr.push(`${xForIdx(idx)},${yForVal(pt.val)}`);
                  else if (curr.length > 0) {
                    segments.push(curr);
                    curr = [];
                  }
                });
                if (curr.length > 0) segments.push(curr);
                return (
                  <React.Fragment key={s.ticker}>
                    {segments.map((seg, i) =>
                      seg.length >= 2 ? (
                        <Polyline key={`${s.ticker}-${i}`} points={seg.join(" ")} fill="none" stroke={s.color} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
                      ) : null,
                    )}
                    {s.points.map((pt, idx) =>
                      pt.val !== null ? (
                        <Circle key={`${s.ticker}-pt-${idx}`} cx={xForIdx(idx)} cy={yForVal(pt.val)} r={idx === activeIdx ? 4.2 : 2.3} fill={s.color} stroke={colors.surface.surface} strokeWidth={idx === activeIdx ? 1.5 : 0.8} />
                      ) : null,
                    )}
                  </React.Fragment>
                );
              })}
              {xLabelIndices.map((idx) => (
                <SvgText key={idx} x={xForIdx(idx)} y={CHART_HEIGHT - 6} fill={idx === activeIdx ? colors.ink.primary : colors.ink.subtle} fontSize={9.5} fontWeight={idx === activeIdx ? "700" : "500"} textAnchor={idx === 0 ? "start" : idx === count - 1 ? "end" : "middle"}>
                  {formatCompactPeriodVi(dataset.periods[idx], periodType)}
                </SvgText>
              ))}
            </Svg>

            <View style={[styles.touchOverlay, { left: PAD_LEFT, right: PAD_RIGHT, top: 0, height: CHART_HEIGHT - PAD_BOTTOM }]}>
              {dataset.periods.map((period, idx) => (
                <Pressable
                  key={period}
                  testID={`${testID}-period-${idx}`}
                  onPress={() => {
                    void triggerFilterToggleHaptic();
                    setSelectedIdx(idx);
                  }}
                  accessibilityRole="button"
                  accessibilityLabel={`Xem dữ liệu kỳ ${formatPeriodLabelVi(period, periodType)}`}
                  style={styles.touchCol}
                />
              ))}
            </View>
          </View>
        </>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  metricPill: { minHeight: 30, borderWidth: 1, justifyContent: "center", alignItems: "center" },
  box: { borderWidth: 1, borderCurve: "continuous" },
  hudValuesRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  hudChip: { flexDirection: "row", alignItems: "center", gap: 4 },
  dot: { width: 8, height: 8 },
  chartWrap: { width: "100%", position: "relative", overflow: "hidden" },
  touchOverlay: { position: "absolute", flexDirection: "row" },
  touchCol: { flex: 1, height: "100%" },
});
