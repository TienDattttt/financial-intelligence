import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Line, Polyline, Rect, Text as SvgText } from "react-native-svg";

import type { CompanyProfileResponse } from "@/api/queries/company";
import type { PeriodType } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatCompactPeriodVi,
  formatPercentVi,
  formatPeriodLabelVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";

export type CoreEarningsPoint = CompanyProfileResponse["core_earnings_series"][number];

export interface CoreEarningsTrendSvgProps {
  readonly series: readonly CoreEarningsPoint[];
  readonly periodType: PeriodType;
  readonly testID?: string;
}

const CHART_HEIGHT = 156;
const FALLBACK_WIDTH = 308;
const PAD_X = 10;
const PAD_TOP = 14;
const PAD_BOTTOM = 24;

function isFiniteNum(v: number | null | undefined): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

export function CoreEarningsTrendSvg({
  series,
  periodType,
  testID = "s11-core-earnings-trend",
}: CoreEarningsTrendSvgProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [canvasWidth, setCanvasWidth] = useState<number>(FALLBACK_WIDTH);
  const [selectedDate, setSelectedDate] = useState<string | null>(null);

  const txt = useMemo(
    () => ({
      cap: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize },
      capBold: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" as const },
      monoCap: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize },
      monoVal: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoCell.fontSize, fontWeight: "700" as const },
      body: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize },
    }),
    [typography],
  );

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 0 && Math.abs(nextW - canvasWidth) >= 2) setCanvasWidth(nextW);
  };

  const ordered = useMemo(
    () => [...series].sort((a, b) => a.period_end_date.localeCompare(b.period_end_date)).slice(-10),
    [series],
  );

  const activeIdx = useMemo(() => {
    if (ordered.length === 0) return -1;
    if (selectedDate) {
      const idx = ordered.findIndex((pt) => pt.period_end_date === selectedDate);
      if (idx >= 0) return idx;
    }
    return ordered.length - 1;
  }, [ordered, selectedDate]);

  const activePoint = activeIdx >= 0 ? ordered[activeIdx] ?? null : null;
  const safeWidth = Number.isFinite(canvasWidth) && canvasWidth > PAD_X * 2 + 40 ? canvasWidth : FALLBACK_WIDTH;
  const plotW = Math.max(60, safeWidth - PAD_X * 2);
  const plotH = CHART_HEIGHT - PAD_TOP - PAD_BOTTOM;

  const geometry = useMemo(() => {
    if (ordered.length === 0) return null;
    const profits = ordered.map((p) => p.core_operating_profit_ttm).filter((v): v is number => isFiniteNum(v));
    const margins = ordered.map((p) => p.core_operating_margin).filter((v): v is number => isFiniteNum(v));
    if (profits.length === 0 && margins.length === 0) return null;

    const minP = profits.length > 0 ? Math.min(0, ...profits) : 0;
    const maxP = profits.length > 0 ? Math.max(0, ...profits) : 1;
    const spanP = Math.max(1, maxP - minP);
    const toProfitY = (val: number) =>
      Number((PAD_TOP + (1 - Math.max(0, Math.min(1, (val - minP) / spanP))) * plotH).toFixed(2));
    const zeroY = toProfitY(0);

    const rawMinM = margins.length > 0 ? Math.min(...margins) : 0;
    const rawMaxM = margins.length > 0 ? Math.max(...margins) : 0.2;
    const rawSpanM = rawMaxM - rawMinM;
    const padM = !Number.isFinite(rawSpanM) || rawSpanM <= 1e-9 ? Math.max(Math.abs(rawMinM) * 0.2, 0.05) : rawSpanM * 0.16;
    const minM = rawMinM - padM;
    const spanM = Math.max(1e-9, rawMaxM + padM - minM);
    const toMarginY = (val: number) =>
      Number((PAD_TOP + (1 - Math.max(0, Math.min(1, (val - minM) / spanM))) * plotH).toFixed(2));

    const slotW = plotW / ordered.length;
    const barW = Math.max(10, Math.min(26, Math.floor(slotW * 0.56)));
    const lineSegs: string[] = [];
    let curSeg: string[] = [];

    const bars = ordered.map((pt, idx) => {
      const cx = Number((PAD_X + slotW * (idx + 0.5)).toFixed(2));
      const profit = isFiniteNum(pt.core_operating_profit_ttm) ? pt.core_operating_profit_ttm : null;
      const margin = isFiniteNum(pt.core_operating_margin) ? pt.core_operating_margin : null;
      let barY = zeroY;
      let barH = 0;
      if (profit !== null) {
        const py = toProfitY(profit);
        barY = Math.min(py, zeroY);
        barH = Math.max(2, Number(Math.abs(py - zeroY).toFixed(2)));
      }
      const marginY = margin !== null ? toMarginY(margin) : null;
      if (marginY !== null) curSeg.push(`${cx},${marginY}`);
      else if (curSeg.length > 0) {
        if (curSeg.length >= 2) lineSegs.push(curSeg.join(" "));
        curSeg = [];
      }
      return { pt, idx, cx, barX: Number((cx - barW / 2).toFixed(2)), barY, barH, isNeg: (profit ?? 0) < 0, marginY };
    });

    if (curSeg.length >= 2) lineSegs.push(curSeg.join(" "));
    return { bars, barW, zeroY, lineSegs };
  }, [ordered, plotH, plotW]);

  const a11yLabel = useMemo(() => {
    if (!activePoint) return "Biểu đồ xu hướng lợi nhuận hoạt động cốt lõi: chưa có dữ liệu.";
    return `Biểu đồ xu hướng lợi nhuận hoạt động cốt lõi (${ordered.length} kỳ). Kỳ ${formatPeriodLabelVi(activePoint.period_end_date, periodType)}: LN lõi TTM ${formatVndBillionsVi(activePoint.core_operating_profit_ttm, { accountingNegative: true, withUnit: true })}, biên lõi ${formatPercentVi(activePoint.core_operating_margin, { decimals: 1 })}.`;
  }, [activePoint, ordered.length, periodType]);

  if (!geometry) {
    return (
      <View testID={`${testID}-empty`} accessible accessibilityRole="text" accessibilityLabel={a11yLabel} style={[styles.box, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md, padding: spacing[3] }]}>
        <Text style={[txt.body, { color: colors.ink.muted, textAlign: "center" }]}>
          Chưa đủ dữ liệu chuỗi lợi nhuận hoạt động cốt lõi.
        </Text>
      </View>
    );
  }

  const xLabelIndices = Array.from(new Set([0, Math.floor((ordered.length - 1) / 2), ordered.length - 1]));

  return (
    <View style={{ gap: spacing[2] }}>
      {activePoint ? (
        <View testID={`${testID}-hud`} style={[styles.box, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md, paddingHorizontal: spacing["2_5"], paddingVertical: spacing[2], gap: 3 }]}>
          <View style={styles.hudRow}>
            <Text style={[txt.capBold, { color: colors.ink.primary }]}>
              {formatPeriodLabelVi(activePoint.period_end_date, periodType)}
            </Text>
            <Text selectable style={[txt.monoVal, { color: colors.brand.accentInk }]}>
              {formatVndBillionsVi(activePoint.core_operating_profit_ttm, { accountingNegative: true, withUnit: true })}
            </Text>
          </View>
          <View style={styles.hudRow}>
            <Text style={[txt.monoCap, { color: colors.risk.low, fontWeight: "600" }]}>
              {`Biên lõi ${formatPercentVi(activePoint.core_operating_margin, { decimals: 1 })}`}
            </Text>
            <Text style={[txt.monoCap, { color: colors.ink.muted }]}>
              {`Lõi/EBT ${formatPercentVi(activePoint.core_to_ebt_ratio, { decimals: 1 })}`}
            </Text>
          </View>
        </View>
      ) : null}

      <View testID={`${testID}-chart`} accessible accessibilityRole="image" accessibilityLabel={a11yLabel} onLayout={handleLayout} style={styles.chartWrap}>
        <Svg testID={`${testID}-svg`} width={safeWidth} height={CHART_HEIGHT} viewBox={`0 0 ${safeWidth} ${CHART_HEIGHT}`}>
          <Line x1={PAD_X} y1={geometry.zeroY} x2={safeWidth - PAD_X} y2={geometry.zeroY} stroke={colors.border.strong} strokeWidth={1} />
          {geometry.bars.map((bar) => (
            <Rect
              key={`b-${bar.idx}`}
              x={bar.barX}
              y={bar.barY}
              width={geometry.barW}
              height={bar.barH}
              rx={radius.sm}
              ry={radius.sm}
              fill={bar.isNeg ? colors.risk.high : colors.brand.accentInk}
              fillOpacity={bar.idx === activeIdx ? 0.95 : 0.45}
            />
          ))}
          {geometry.lineSegs.map((pts, idx) => (
            <Polyline key={`m-${idx}`} points={pts} fill="none" stroke={colors.risk.low} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
          ))}
          {geometry.bars.map((bar) =>
            bar.marginY !== null ? (
              <Circle key={`d-${bar.idx}`} cx={bar.cx} cy={bar.marginY} r={bar.idx === activeIdx ? 4 : 2.5} fill={colors.risk.low} stroke={colors.surface.surface} strokeWidth={1.2} />
            ) : null,
          )}
          {xLabelIndices.map((idx) => {
            const bar = geometry.bars[idx];
            if (!bar) return null;
            const anchor = idx === 0 ? "start" : idx === ordered.length - 1 ? "end" : "middle";
            return (
              <SvgText key={`x-${idx}`} x={bar.cx} y={CHART_HEIGHT - 6} fill={colors.ink.subtle} fontSize={9.5} textAnchor={anchor}>
                {formatCompactPeriodVi(bar.pt.period_end_date, periodType)}
              </SvgText>
            );
          })}
        </Svg>

        <View style={[styles.hitOverlay, { left: PAD_X, right: PAD_X }]}>
          {geometry.bars.map((bar) => (
            <Pressable
              key={bar.pt.period_end_date}
              testID={`${testID}-period-${bar.idx}`}
              onPress={() => setSelectedDate(bar.pt.period_end_date)}
              accessibilityRole="button"
              accessibilityLabel={`Xem lợi nhuận cốt lõi kỳ ${formatPeriodLabelVi(bar.pt.period_end_date, periodType)}`}
              style={styles.hitCol}
            />
          ))}
        </View>
      </View>

      <View style={[styles.legendRow, { gap: spacing[3] }]}>
        <View style={styles.legendItem}>
          <View style={[styles.barSwatch, { backgroundColor: colors.brand.accentInk, borderRadius: radius.sm }]} />
          <Text style={[txt.cap, { color: colors.ink.muted }]}>LN lõi TTM (tỷ)</Text>
        </View>
        <View style={styles.legendItem}>
          <View style={[styles.lineSwatch, { backgroundColor: colors.risk.low }]} />
          <Text style={[txt.cap, { color: colors.ink.muted }]}>Biên LN cốt lõi (%)</Text>
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  box: { borderCurve: "continuous" },
  hudRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  chartWrap: { width: "100%", position: "relative", overflow: "hidden" },
  hitOverlay: { position: "absolute", top: 0, bottom: 0, flexDirection: "row" },
  hitCol: { flex: 1 },
  legendRow: { flexDirection: "row", justifyContent: "center", alignItems: "center", flexWrap: "wrap" },
  legendItem: { flexDirection: "row", alignItems: "center", gap: 5 },
  barSwatch: { width: 10, height: 10 },
  lineSwatch: { width: 12, height: 2.5 },
});
