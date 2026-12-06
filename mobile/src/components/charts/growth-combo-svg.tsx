import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View, useWindowDimensions, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Line, Polyline, Rect, Text as SvgText } from "react-native-svg";

import type { PeriodView } from "@/api/queries/company";
import { SkeletonShimmer } from "@/components/system-state-block";
import type { PeriodType } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import type { components } from "@/types/api.generated";
import {
  TABULAR_NUMS_STYLE,
  formatCompactPeriodVi,
  formatNumberVi,
  formatPercentVi,
  formatPeriodLabelVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";

type GrowthPointItem = components["schemas"]["GrowthPoint"];

export interface GrowthComboSvgProps {
  readonly ticker: string;
  readonly points: readonly GrowthPointItem[];
  readonly periodType: PeriodType;
  readonly localPeriodView?: PeriodView;
  readonly onChangeLocalPeriodView?: (next: "TTM" | "Quarterly") => void;
  readonly isLoading?: boolean;
  readonly testID?: string;
}

const CHART_HEIGHT = 172;
const PAD_TOP = 14;
const PAD_BOTTOM = 24;
const PAD_LEFT = 4;
const PAD_RIGHT = 44;

const toBillions = (v: number | null | undefined): number | null =>
  typeof v === "number" && Number.isFinite(v) ? v / 1_000_000_000 : null;

export function GrowthComboSvg({
  ticker,
  points,
  periodType,
  localPeriodView = "TTM",
  onChangeLocalPeriodView,
  isLoading = false,
  testID = "s08-growth-combo",
}: GrowthComboSvgProps): React.ReactElement {
  const { width: windowWidth } = useWindowDimensions();
  const { colors, radius, spacing, typography } = useTheme();
  const [selectedIdx, setSelectedIdx] = useState<number | null>(null);
  const [measuredWidth, setMeasuredWidth] = useState<number>(Math.max(240, Math.floor(windowWidth - 48)));

  const sansCaption = { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize };
  const monoCaption = [TABULAR_NUMS_STYLE, { fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }];

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 0 && Math.abs(nextW - measuredWidth) >= 2) setMeasuredWidth(nextW);
  };

  const maxPeriods = windowWidth <= 385 ? 8 : 10;
  const rows = useMemo(() => {
    const sorted = [...points].sort((a, b) => a.period_end_date.localeCompare(b.period_end_date));
    return sorted.slice(-maxPeriods).map((pt) => ({
      periodEndDate: pt.period_end_date,
      label: formatPeriodLabelVi(pt.period_end_date, periodType),
      shortLabel: formatCompactPeriodVi(pt.period_end_date, periodType),
      revRaw: pt.IS_NET_REVENUE ?? null,
      niRaw: pt.IS_NET_INCOME ?? null,
      cfoRaw: pt.CF_OPERATING_CASH_FLOW ?? null,
      revBil: toBillions(pt.IS_NET_REVENUE),
      niBil: toBillions(pt.IS_NET_INCOME),
      cfoBil: toBillions(pt.CF_OPERATING_CASH_FLOW),
      qoq: typeof pt.revenue_growth_qoq === "number" && Number.isFinite(pt.revenue_growth_qoq) ? pt.revenue_growth_qoq : null,
      qoqFlag: pt.revenue_growth_qoq_flag ?? null,
    }));
  }, [maxPeriods, periodType, points]);

  const activeIndex = selectedIdx !== null && selectedIdx >= 0 && selectedIdx < rows.length ? selectedIdx : rows.length - 1;
  const activeRow = activeIndex >= 0 ? rows[activeIndex] : null;
  const chartWidth = Math.max(200, Number.isFinite(measuredWidth) ? measuredWidth : 300);
  const plotW = Math.max(80, chartWidth - PAD_LEFT - PAD_RIGHT);
  const plotH = CHART_HEIGHT - PAD_TOP - PAD_BOTTOM;

  const geometry = useMemo(() => {
    if (rows.length === 0) return null;
    const nums: number[] = [0];
    for (const r of rows) {
      if (r.revBil !== null) nums.push(r.revBil);
      if (r.niBil !== null) nums.push(r.niBil);
      if (r.cfoBil !== null) nums.push(r.cfoBil);
    }
    let minV = Math.min(...nums);
    let maxV = Math.max(...nums);
    if (maxV - minV < 1e-6) {
      maxV += 10;
      minV = Math.min(0, minV);
    }
    const pad = (maxV - minV) * 0.1;
    const dMin = minV < 0 ? minV - pad : 0;
    const dMax = maxV + pad;
    const span = Math.max(1e-6, dMax - dMin);
    const slotW = plotW / rows.length;
    const barW = Math.max(10, Math.min(26, slotW * 0.56));
    const toY = (v: number) => Number((PAD_TOP + (1 - (v - dMin) / span) * plotH).toFixed(2));
    const zeroY = toY(0);

    const slots = rows.map((r, idx) => ({
      cx: Number((PAD_LEFT + idx * slotW + slotW / 2).toFixed(2)),
      revY: r.revBil !== null ? toY(r.revBil) : null,
      niY: r.niBil !== null ? toY(r.niBil) : null,
      cfoY: r.cfoBil !== null ? toY(r.cfoBil) : null,
      row: r,
    }));
    const niPoints = slots.filter((s) => s.niY !== null).map((s) => `${s.cx},${s.niY}`).join(" ");
    const cfoPoints = slots.filter((s) => s.cfoY !== null).map((s) => `${s.cx},${s.cfoY}`).join(" ");
    const guides = [dMax, dMin + span * 0.5, dMin].map((v) => ({ v, y: toY(v) }));
    return { slots, slotW, barW, zeroY, niPoints, cfoPoints, guides };
  }, [plotH, plotW, rows]);

  if (isLoading && rows.length === 0) return <SkeletonShimmer height={210} testID={`${testID}-skeleton`} />;
  if (rows.length === 0 || !geometry || !activeRow) {
    return (
      <View
        testID={`${testID}-empty`}
        style={[styles.emptyBox, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing[3] }]}
      >
        <Text style={[sansCaption, { color: colors.ink.muted, textAlign: "center" }]}>
          Chưa có chuỗi Doanh thu / LNST / CFO cho phạm vi báo cáo này.
        </Text>
      </View>
    );
  }

  const labelStep = rows.length > 6 ? 2 : 1;

  return (
    <View testID={testID} style={{ gap: spacing[2] }}>
      <View style={[styles.topRow, { gap: spacing[2] }]}>
        <View style={styles.flexOne}>
          <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }}>
            {`Doanh thu ${activeRow.label}: ${formatVndBillionsVi(activeRow.revRaw, { withUnit: true })}`}
          </Text>
          {localPeriodView === "Quarterly" && activeRow.qoq !== null ? (
            <Text style={[...monoCaption, { color: activeRow.qoq >= 0 ? colors.market.up : colors.market.down, fontWeight: "600" }]}>
              {`QoQ ${formatPercentVi(activeRow.qoq, { signed: true, decimals: 1 })}`}
            </Text>
          ) : localPeriodView === "Quarterly" && activeRow.qoqFlag === "MIXED_TAXONOMY" ? (
            <Text style={[sansCaption, { color: colors.risk.mid }]}>Khóa QoQ qua ranh giới TT200 → TT99</Text>
          ) : null}
        </View>

        {periodType === "QUARTER" && onChangeLocalPeriodView ? (
          <View style={[styles.toggleWrap, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md }]}>
            {([["TTM", "TTM (4Q)"], ["Quarterly", "Quý"]] as const).map(([mode, lbl]) => {
              const selected = localPeriodView === mode;
              return (
                <Pressable
                  key={mode}
                  testID={`${testID}-view-${mode.toLowerCase()}`}
                  onPress={() => {
                    if (!selected) {
                      void triggerFilterToggleHaptic();
                      setSelectedIdx(null);
                      onChangeLocalPeriodView(mode);
                    }
                  }}
                  accessibilityRole="tab"
                  accessibilityLabel={`Chế độ biểu đồ tăng trưởng ${lbl}`}
                  accessibilityState={{ selected }}
                  style={[styles.toggleBtn, { backgroundColor: selected ? colors.brand.primary : "transparent", borderRadius: radius.sm }]}
                >
                  <Text style={[sansCaption, { color: selected ? colors.brand.primaryForeground : colors.ink.muted, fontWeight: "600" }]}>
                    {lbl}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        ) : null}
      </View>

      <View
        testID={`${testID}-hud`}
        style={[styles.hudBar, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md, paddingHorizontal: spacing[2], paddingVertical: spacing["1_5"], gap: spacing[2] }]}
      >
        {[
          { label: "Doanh thu", val: formatVndBillionsVi(activeRow.revRaw, { withUnit: true }), color: colors.ink.subtle },
          { label: "LNST", val: formatVndBillionsVi(activeRow.niRaw, { accountingNegative: true, withUnit: true }), color: colors.risk.low },
          { label: "CFO", val: formatVndBillionsVi(activeRow.cfoRaw, { accountingNegative: true, withUnit: true }), color: colors.risk.mid },
        ].map((item) => (
          <View key={item.label} style={styles.hudCol}>
            <Text style={[sansCaption, { color: item.color, fontWeight: "600" }]}>{item.label}</Text>
            <Text style={[...monoCaption, { color: colors.ink.primary, fontWeight: "700" }]}>{item.val}</Text>
          </View>
        ))}
      </View>

      <View
        onLayout={handleLayout}
        accessible
        accessibilityRole="image"
        accessibilityLabel={`Biểu đồ tăng trưởng ${ticker}: ${activeRow.label}, doanh thu ${formatVndBillionsVi(activeRow.revRaw, { withUnit: true })}, LNST ${formatVndBillionsVi(activeRow.niRaw, { withUnit: true })}.`}
        style={styles.canvasWrap}
      >
        <Svg testID={`${testID}-svg`} width={chartWidth} height={CHART_HEIGHT} viewBox={`0 0 ${chartWidth} ${CHART_HEIGHT}`}>
          {geometry.guides.map((g, idx) => (
            <React.Fragment key={idx}>
              <Line x1={PAD_LEFT} y1={g.y} x2={PAD_LEFT + plotW} y2={g.y} stroke={colors.border.chartSplitLine} strokeWidth={1} strokeDasharray="3 3" />
              <SvgText x={chartWidth - 2} y={g.y + 3} fill={colors.ink.subtle} fontSize={9} textAnchor="end">
                {formatNumberVi(g.v, 0)}
              </SvgText>
            </React.Fragment>
          ))}
          <Line x1={PAD_LEFT} y1={geometry.zeroY} x2={PAD_LEFT + plotW} y2={geometry.zeroY} stroke={colors.border.strong} strokeWidth={1.1} />

          {geometry.slots.map((slot, idx) => {
            const isActive = idx === activeIndex;
            const barTop = slot.revY !== null ? Math.min(slot.revY, geometry.zeroY) : geometry.zeroY;
            const barH = slot.revY !== null ? Math.max(2, Math.abs(geometry.zeroY - slot.revY)) : 0;
            return (
              <React.Fragment key={slot.row.periodEndDate}>
                {isActive ? (
                  <Rect x={Number((PAD_LEFT + idx * geometry.slotW).toFixed(2))} y={PAD_TOP} width={Number(geometry.slotW.toFixed(2))} height={plotH} fill={colors.brand.accentSoft} fillOpacity={0.45} />
                ) : null}
                {barH > 0 ? (
                  <Rect x={Number((slot.cx - geometry.barW / 2).toFixed(2))} y={Number(barTop.toFixed(2))} width={Number(geometry.barW.toFixed(2))} height={Number(barH.toFixed(2))} rx={3} ry={3} fill={colors.brand.primary} fillOpacity={isActive ? 0.95 : 0.68} />
                ) : null}
                {idx % labelStep === 0 || idx === rows.length - 1 ? (
                  <SvgText x={slot.cx} y={CHART_HEIGHT - 6} fill={isActive ? colors.ink.primary : colors.ink.subtle} fontSize={9} fontWeight={isActive ? "700" : "500"} textAnchor="middle">
                    {slot.row.shortLabel}
                  </SvgText>
                ) : null}
              </React.Fragment>
            );
          })}

          {geometry.niPoints.includes(" ") ? <Polyline points={geometry.niPoints} fill="none" stroke={colors.risk.low} strokeWidth={2.2} strokeLinejoin="round" /> : null}
          {geometry.cfoPoints.includes(" ") ? <Polyline points={geometry.cfoPoints} fill="none" stroke={colors.risk.mid} strokeWidth={1.8} strokeDasharray="4 3" strokeLinejoin="round" /> : null}

          {geometry.slots.map((slot, idx) => (
            <React.Fragment key={`d-${idx}`}>
              {slot.niY !== null ? <Circle cx={slot.cx} cy={slot.niY} r={idx === activeIndex ? 3.8 : 2.5} fill={colors.risk.low} stroke={colors.surface.surface} strokeWidth={1} /> : null}
              {slot.cfoY !== null ? <Circle cx={slot.cx} cy={slot.cfoY} r={idx === activeIndex ? 3.5 : 2.2} fill={colors.risk.mid} stroke={colors.surface.surface} strokeWidth={1} /> : null}
            </React.Fragment>
          ))}
        </Svg>

        <View style={[styles.touchOverlay, { left: PAD_LEFT, width: plotW, height: CHART_HEIGHT }]}>
          {rows.map((r, idx) => (
            <Pressable
              key={r.periodEndDate}
              testID={`${testID}-col-${idx}`}
              onPress={() => {
                void triggerFilterToggleHaptic();
                setSelectedIdx(idx);
              }}
              accessibilityRole="button"
              accessibilityLabel={`Xem doanh thu và lợi nhuận kỳ ${r.label}`}
              style={styles.touchSlice}
            />
          ))}
        </View>
      </View>

      <View style={[styles.legendRow, { gap: spacing[3] }]}>
        {[
          { label: "Doanh thu (tỷ)", color: colors.brand.primary },
          { label: "LNST", color: colors.risk.low },
          { label: "CFO (nét đứt)", color: colors.risk.mid },
        ].map((item) => (
          <View key={item.label} style={[styles.legendItem, { gap: 4 }]}>
            <View style={[styles.legendSwatch, { backgroundColor: item.color, borderRadius: radius.sm }]} />
            <Text style={[sansCaption, { color: colors.ink.muted }]}>{item.label}</Text>
          </View>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  emptyBox: { borderWidth: 1, borderCurve: "continuous" },
  topRow: { flexDirection: "row", alignItems: "flex-start", justifyContent: "space-between" },
  toggleWrap: { flexDirection: "row", borderWidth: 1, padding: 2, gap: 2, borderCurve: "continuous" },
  toggleBtn: { paddingHorizontal: 8, paddingVertical: 4 },
  hudBar: { flexDirection: "row", justifyContent: "space-between", borderCurve: "continuous" },
  hudCol: { flex: 1, gap: 1 },
  canvasWrap: { width: "100%", position: "relative", overflow: "hidden" },
  touchOverlay: { position: "absolute", top: 0, flexDirection: "row" },
  touchSlice: { flex: 1, height: "100%" },
  legendRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  legendItem: { flexDirection: "row", alignItems: "center" },
  legendSwatch: { width: 8, height: 8 },
});
