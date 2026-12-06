import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View, useWindowDimensions, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Line, Polyline, Rect, Text as SvgText } from "react-native-svg";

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

type CapitalStructurePointItem = components["schemas"]["CapitalStructurePoint"];

export interface CapitalStructureSvgProps {
  readonly ticker: string;
  readonly points: readonly CapitalStructurePointItem[];
  readonly periodType: PeriodType;
  readonly testID?: string;
}

const CHART_HEIGHT = 172;
const PAD_TOP = 14;
const PAD_BOTTOM = 24;
const PAD_LEFT = 4;
const PAD_RIGHT = 44;

const toBillions = (v: number | null | undefined): number | null =>
  typeof v === "number" && Number.isFinite(v) ? v / 1_000_000_000 : null;

export function CapitalStructureSvg({
  ticker,
  points,
  periodType,
  testID = "s08-capital-structure",
}: CapitalStructureSvgProps): React.ReactElement {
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
    return sorted.slice(-maxPeriods).map((pt) => {
      const assetsRaw = pt.BS_TOTAL_ASSETS ?? null;
      const equityRaw = pt.BS_TOTAL_EQUITY ?? null;
      const liabRaw = pt.BS_TOTAL_LIABILITIES ?? null;
      const debtRaw = pt.total_debt ?? null;
      const liabToAssets =
        typeof liabRaw === "number" && typeof assetsRaw === "number" && Number.isFinite(liabRaw) && Number.isFinite(assetsRaw) && assetsRaw > 0
          ? liabRaw / assetsRaw
          : null;
      return {
        periodEndDate: pt.period_end_date,
        label: formatPeriodLabelVi(pt.period_end_date, periodType),
        shortLabel: formatCompactPeriodVi(pt.period_end_date, periodType),
        assetsRaw,
        equityRaw,
        liabRaw,
        debtRaw,
        assetsBil: toBillions(assetsRaw),
        equityBil: toBillions(equityRaw),
        liabBil: toBillions(liabRaw),
        debtBil: toBillions(debtRaw),
        liabToAssets,
      };
    });
  }, [maxPeriods, periodType, points]);

  const activeIndex = selectedIdx !== null && selectedIdx >= 0 && selectedIdx < rows.length ? selectedIdx : rows.length - 1;
  const activeRow = activeIndex >= 0 ? rows[activeIndex] : null;
  const chartWidth = Math.max(200, Number.isFinite(measuredWidth) ? measuredWidth : 300);
  const plotW = Math.max(80, chartWidth - PAD_LEFT - PAD_RIGHT);
  const plotH = CHART_HEIGHT - PAD_TOP - PAD_BOTTOM;

  const geometry = useMemo(() => {
    if (rows.length === 0) return null;
    const vals: number[] = [0];
    for (const r of rows) {
      vals.push(Math.max(0, r.equityBil ?? 0) + Math.max(0, r.liabBil ?? 0));
      if (r.equityBil !== null && r.equityBil < 0) vals.push(r.equityBil);
      if (r.assetsBil !== null) vals.push(r.assetsBil);
      if (r.debtBil !== null) vals.push(r.debtBil);
    }
    let minV = Math.min(...vals);
    let maxV = Math.max(...vals);
    if (maxV - minV < 1e-6) maxV += 10;
    const pad = (maxV - minV) * 0.1;
    const dMin = minV < 0 ? minV - pad : 0;
    const dMax = maxV + pad;
    const span = Math.max(1e-6, dMax - dMin);
    const slotW = plotW / rows.length;
    const barW = Math.max(10, Math.min(26, slotW * 0.56));
    const toY = (v: number) => Number((PAD_TOP + (1 - (v - dMin) / span) * plotH).toFixed(2));
    const zeroY = toY(0);

    const slots = rows.map((r, idx) => {
      const cx = Number((PAD_LEFT + idx * slotW + slotW / 2).toFixed(2));
      const eq = r.equityBil ?? 0;
      const liab = Math.max(0, r.liabBil ?? 0);
      const posEq = Math.max(0, eq);
      return {
        cx,
        eqTopY: eq >= 0 ? toY(eq) : zeroY,
        eqH: r.equityBil !== null ? Math.abs(zeroY - toY(eq)) : 0,
        eqNegative: eq < 0,
        liabTopY: toY(posEq + liab),
        liabH: r.liabBil !== null ? Math.abs(toY(posEq) - toY(posEq + liab)) : 0,
        assetsY: r.assetsBil !== null ? toY(r.assetsBil) : null,
        debtY: r.debtBil !== null ? toY(r.debtBil) : null,
        row: r,
      };
    });
    const assetsLine = slots.filter((s) => s.assetsY !== null).map((s) => `${s.cx},${s.assetsY}`).join(" ");
    const debtLine = slots.filter((s) => s.debtY !== null).map((s) => `${s.cx},${s.debtY}`).join(" ");
    const guides = [dMax, dMin + span * 0.5, dMin].map((v) => ({ v, y: toY(v) }));
    return { slots, slotW, barW, zeroY, assetsLine, debtLine, guides };
  }, [plotH, plotW, rows]);

  if (rows.length === 0 || !geometry || !activeRow) {
    return (
      <View
        testID={`${testID}-empty`}
        style={[styles.emptyBox, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing[3] }]}
      >
        <Text style={[sansCaption, { color: colors.ink.muted, textAlign: "center" }]}>
          Chưa có chuỗi cơ cấu Tài sản / Nguồn vốn cho phạm vi báo cáo này.
        </Text>
      </View>
    );
  }

  const labelStep = rows.length > 6 ? 2 : 1;

  return (
    <View testID={testID} style={{ gap: spacing[2] }}>
      <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }}>
        {`Cơ cấu vốn ${activeRow.label} · Nợ / Tổng TS ${formatPercentVi(activeRow.liabToAssets, { decimals: 1 })}`}
      </Text>

      <View
        testID={`${testID}-hud`}
        style={[styles.hudBar, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md, paddingHorizontal: spacing[2], paddingVertical: spacing["1_5"], gap: spacing["1_5"] }]}
      >
        {[
          { label: "Tổng TS", val: formatVndBillionsVi(activeRow.assetsRaw, { withUnit: true }), color: colors.brand.accentInk },
          { label: "VCSH", val: formatVndBillionsVi(activeRow.equityRaw, { accountingNegative: true, withUnit: true }), color: colors.brand.primary },
          { label: "Nợ PT", val: formatVndBillionsVi(activeRow.liabRaw, { withUnit: true }), color: colors.risk.mid },
          { label: "Nợ vay", val: formatVndBillionsVi(activeRow.debtRaw, { withUnit: true }), color: colors.risk.high },
        ].map((item) => (
          <View key={item.label} style={styles.hudCell}>
            <Text numberOfLines={1} style={[sansCaption, { color: item.color, fontWeight: "600" }]}>{item.label}</Text>
            <Text numberOfLines={1} style={[...monoCaption, { color: colors.ink.primary, fontWeight: "700" }]}>{item.val}</Text>
          </View>
        ))}
      </View>

      <View
        onLayout={handleLayout}
        accessible
        accessibilityRole="image"
        accessibilityLabel={`Biểu đồ cơ cấu vốn ${ticker}: ${activeRow.label}, Nợ trên Tổng tài sản ${formatPercentVi(activeRow.liabToAssets, { decimals: 1 })}.`}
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
            const bx = Number((slot.cx - geometry.barW / 2).toFixed(2));
            return (
              <React.Fragment key={slot.row.periodEndDate}>
                {isActive ? (
                  <Rect x={Number((PAD_LEFT + idx * geometry.slotW).toFixed(2))} y={PAD_TOP} width={Number(geometry.slotW.toFixed(2))} height={plotH} fill={colors.brand.accentSoft} fillOpacity={0.45} />
                ) : null}
                {slot.eqH > 0 ? (
                  <Rect x={bx} y={Number(slot.eqTopY.toFixed(2))} width={Number(geometry.barW.toFixed(2))} height={Math.max(1.5, Number(slot.eqH.toFixed(2)))} fill={slot.eqNegative ? colors.risk.high : colors.brand.primary} fillOpacity={isActive ? 0.95 : 0.78} />
                ) : null}
                {slot.liabH > 0 ? (
                  <Rect x={bx} y={Number(slot.liabTopY.toFixed(2))} width={Number(geometry.barW.toFixed(2))} height={Math.max(1.5, Number(slot.liabH.toFixed(2)))} rx={2} ry={2} fill={colors.risk.mid} fillOpacity={isActive ? 0.85 : 0.56} />
                ) : null}
                {idx % labelStep === 0 || idx === rows.length - 1 ? (
                  <SvgText x={slot.cx} y={CHART_HEIGHT - 6} fill={isActive ? colors.ink.primary : colors.ink.subtle} fontSize={9} fontWeight={isActive ? "700" : "500"} textAnchor="middle">
                    {slot.row.shortLabel}
                  </SvgText>
                ) : null}
              </React.Fragment>
            );
          })}

          {geometry.assetsLine.includes(" ") ? <Polyline points={geometry.assetsLine} fill="none" stroke={colors.brand.accentInk} strokeWidth={2} strokeLinejoin="round" /> : null}
          {geometry.debtLine.includes(" ") ? <Polyline points={geometry.debtLine} fill="none" stroke={colors.risk.high} strokeWidth={1.8} strokeDasharray="4 3" strokeLinejoin="round" /> : null}

          {geometry.slots.map((slot, idx) => (
            <React.Fragment key={`d-${idx}`}>
              {slot.assetsY !== null ? <Circle cx={slot.cx} cy={slot.assetsY} r={idx === activeIndex ? 3.5 : 2.2} fill={colors.brand.accentInk} /> : null}
              {slot.debtY !== null ? <Circle cx={slot.cx} cy={slot.debtY} r={idx === activeIndex ? 3.5 : 2.2} fill={colors.risk.high} /> : null}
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
              accessibilityLabel={`Xem cơ cấu vốn kỳ ${r.label}`}
              style={styles.touchSlice}
            />
          ))}
        </View>
      </View>

      <View style={[styles.legendRow, { gap: spacing[3] }]}>
        {[
          { label: "VCSH", color: colors.brand.primary },
          { label: "Nợ phải trả", color: colors.risk.mid },
          { label: "Tổng TS", color: colors.brand.accentInk },
          { label: "Nợ vay (đứt)", color: colors.risk.high },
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
  emptyBox: { borderWidth: 1, borderCurve: "continuous" },
  hudBar: { flexDirection: "row", flexWrap: "wrap", borderCurve: "continuous" },
  hudCell: { minWidth: "46%", flex: 1, gap: 1 },
  canvasWrap: { width: "100%", position: "relative", overflow: "hidden" },
  touchOverlay: { position: "absolute", top: 0, flexDirection: "row" },
  touchSlice: { flex: 1, height: "100%" },
  legendRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  legendItem: { flexDirection: "row", alignItems: "center" },
  legendSwatch: { width: 8, height: 8 },
});
