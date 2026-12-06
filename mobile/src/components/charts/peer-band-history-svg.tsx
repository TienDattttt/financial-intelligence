import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Line, Polygon, Polyline, Rect, Text as SvgText } from "react-native-svg";

import type { CompanyBenchmarksResponse } from "@/api/queries/company";
import type { PeriodType } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatCompactPeriodVi,
  formatIntegerVi,
  formatNumberVi,
  formatPeriodLabelVi,
  formatRatioByTypeVi,
} from "@/utils/format-vn";

export type PeerBandHistoryPoint = CompanyBenchmarksResponse["history"][number];

export interface PeerBandHistorySvgProps {
  readonly ticker: string;
  readonly metricLabel: string;
  readonly formatType?: string | null;
  readonly periodType: PeriodType;
  readonly history: readonly PeerBandHistoryPoint[];
  readonly testID?: string;
}

const CHART_HEIGHT = 172;
const FALLBACK_WIDTH = 308;
const PAD_LEFT = 46;
const PAD_RIGHT = 12;
const PAD_TOP = 14;
const PAD_BOTTOM = 24;

function isFiniteNum(v: number | null | undefined): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

function isLowSamplePoint(pt: PeerBandHistoryPoint): boolean {
  return (
    pt.peer_group_level === "REGIME_FALLBACK" ||
    (isFiniteNum(pt.peer_count) && pt.peer_count < 5)
  );
}

function formatAxisTick(value: number, formatType: string | null | undefined): string {
  const fmt = formatType?.trim().toUpperCase() ?? "NUMBER";
  if (fmt === "PERCENT") return `${formatNumberVi(value * 100, 0)}%`;
  if (fmt === "CURRENCY_PER_SHARE" || fmt === "DAYS") return formatIntegerVi(value);
  return formatNumberVi(value, 1);
}

export function PeerBandHistorySvg({
  ticker,
  metricLabel,
  formatType = "NUMBER",
  periodType,
  history,
  testID = "s10-peer-band-history",
}: PeerBandHistorySvgProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [canvasWidth, setCanvasWidth] = useState<number>(FALLBACK_WIDTH);
  const [selectedPeriodDate, setSelectedPeriodDate] = useState<string | null>(null);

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

  const sorted = useMemo(
    () => [...history].sort((a, b) => a.period_end_date.localeCompare(b.period_end_date)).slice(-12),
    [history],
  );
  const hasFallbackPeriods = useMemo(() => sorted.some(isLowSamplePoint), [sorted]);

  const activeIdx = useMemo(() => {
    if (sorted.length === 0) return -1;
    if (selectedPeriodDate) {
      const idx = sorted.findIndex((p) => p.period_end_date === selectedPeriodDate);
      if (idx >= 0) return idx;
    }
    return sorted.length - 1;
  }, [selectedPeriodDate, sorted]);

  const activePoint = activeIdx >= 0 ? sorted[activeIdx] ?? null : null;
  const safeWidth =
    Number.isFinite(canvasWidth) && canvasWidth > PAD_LEFT + PAD_RIGHT + 40
      ? canvasWidth
      : FALLBACK_WIDTH;
  const plotW = Math.max(60, safeWidth - PAD_LEFT - PAD_RIGHT);
  const plotH = CHART_HEIGHT - PAD_TOP - PAD_BOTTOM;

  const geometry = useMemo(() => {
    const allVals: number[] = [];
    for (const pt of sorted) {
      if (isFiniteNum(pt.value)) allVals.push(pt.value);
      if (isFiniteNum(pt.peer_p25)) allVals.push(pt.peer_p25);
      if (isFiniteNum(pt.peer_median)) allVals.push(pt.peer_median);
      if (isFiniteNum(pt.peer_p75)) allVals.push(pt.peer_p75);
    }
    if (sorted.length === 0 || allVals.length === 0) return null;

    const rawMin = Math.min(...allVals);
    const rawMax = Math.max(...allVals);
    const rawSpan = rawMax - rawMin;
    const pad = !Number.isFinite(rawSpan) || rawSpan <= 1e-9 ? Math.max(Math.abs(rawMin) * 0.2, 0.5) : rawSpan * 0.14;
    const minY = rawMin - pad;
    const maxY = rawMax + pad;
    const spanY = Math.max(1e-9, maxY - minY);

    const toX = (idx: number) =>
      sorted.length === 1
        ? Number((PAD_LEFT + plotW / 2).toFixed(2))
        : Number((PAD_LEFT + (idx / (sorted.length - 1)) * plotW).toFixed(2));
    const toY = (val: number) =>
      Number((PAD_TOP + (1 - Math.max(0, Math.min(1, (val - minY) / spanY))) * plotH).toFixed(2));

    const bandPolygons: string[] = [];
    let bandSeg: { x: number; y75: number; y25: number }[] = [];
    const flushBand = () => {
      if (bandSeg.length >= 2) {
        bandPolygons.push(
          [...bandSeg.map((s) => `${s.x},${s.y75}`), ...[...bandSeg].reverse().map((s) => `${s.x},${s.y25}`)].join(" "),
        );
      }
      bandSeg = [];
    };

    const medianSegments: string[] = [];
    let medSeg: string[] = [];
    const companySegments: string[] = [];
    let compSeg: string[] = [];

    const points = sorted.map((pt, idx) => {
      const x = toX(idx);
      const compY = isFiniteNum(pt.value) ? toY(pt.value) : null;
      const medY = isFiniteNum(pt.peer_median) ? toY(pt.peer_median) : null;
      if (isFiniteNum(pt.peer_p25) && isFiniteNum(pt.peer_p75)) {
        bandSeg.push({ x, y75: toY(pt.peer_p75), y25: toY(pt.peer_p25) });
      } else {
        flushBand();
      }
      if (medY !== null) medSeg.push(`${x},${medY}`);
      else if (medSeg.length > 0) {
        if (medSeg.length >= 2) medianSegments.push(medSeg.join(" "));
        medSeg = [];
      }
      if (compY !== null) compSeg.push(`${x},${compY}`);
      else if (compSeg.length > 0) {
        if (compSeg.length >= 2) companySegments.push(compSeg.join(" "));
        compSeg = [];
      }
      return { pt, idx, x, compY, lowSample: isLowSamplePoint(pt) };
    });

    flushBand();
    if (medSeg.length >= 2) medianSegments.push(medSeg.join(" "));
    if (compSeg.length >= 2) companySegments.push(compSeg.join(" "));

    const yTicks = [maxY, (minY + maxY) / 2, minY].map((val) => ({
      y: toY(val),
      label: formatAxisTick(val, formatType),
    }));
    const slotW = sorted.length > 1 ? plotW / (sorted.length - 1) : plotW * 0.4;
    return { bandPolygons, medianSegments, companySegments, points, yTicks, slotW };
  }, [formatType, plotH, plotW, sorted]);

  const a11ySummary = useMemo(() => {
    if (!geometry || !activePoint) return `Biểu đồ lịch sử dải P25–P75 ${metricLabel}: chưa có dữ liệu lịch sử.`;
    return `Biểu đồ lịch sử dải P25–P75 ${metricLabel} cho ${ticker}. Kỳ ${formatPeriodLabelVi(activePoint.period_end_date, periodType)}: ${ticker} ${formatRatioByTypeVi(activePoint.value, formatType)}, trung vị ${formatRatioByTypeVi(activePoint.peer_median, formatType)}.`;
  }, [activePoint, formatType, geometry, metricLabel, periodType, ticker]);

  if (!geometry) {
    return (
      <View
        testID={`${testID}-empty`}
        accessible
        accessibilityRole="text"
        accessibilityLabel={a11ySummary}
        style={[styles.box, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md, padding: spacing[3] }]}
      >
        <Text style={[txt.body, { color: colors.ink.muted, textAlign: "center" }]}>
          Chưa có chuỗi lịch sử so sánh ngành cho chỉ số này.
        </Text>
      </View>
    );
  }

  const activeGeo = activeIdx >= 0 ? geometry.points[activeIdx] : null;
  const xLabelIndices = Array.from(new Set([0, Math.floor((sorted.length - 1) / 2), sorted.length - 1]));

  return (
    <View style={{ gap: spacing[2] }}>
      {activePoint ? (
        <View
          testID={`${testID}-hud`}
          style={[styles.box, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md, paddingHorizontal: spacing["2_5"], paddingVertical: spacing[2], gap: 3 }]}
        >
          <View style={styles.hudRow}>
            <Text style={[txt.capBold, { color: colors.ink.primary }]}>
              {`${formatPeriodLabelVi(activePoint.period_end_date, periodType)} · ${ticker}`}
            </Text>
            <Text selectable style={[txt.monoVal, { color: colors.brand.accentInk }]}>
              {formatRatioByTypeVi(activePoint.value, formatType)}
            </Text>
          </View>
          <View style={styles.hudRow}>
            <Text style={[txt.monoCap, { color: colors.ink.muted }]}>
              {`P25 ${formatRatioByTypeVi(activePoint.peer_p25, formatType)} · TV ${formatRatioByTypeVi(activePoint.peer_median, formatType)} · P75 ${formatRatioByTypeVi(activePoint.peer_p75, formatType)}`}
            </Text>
            <Text style={[txt.capBold, TABULAR_NUMS_STYLE, { color: isLowSamplePoint(activePoint) ? colors.risk.mid : colors.ink.subtle }]}>
              {isFiniteNum(activePoint.percentile_rank) ? `PV ${formatIntegerVi(activePoint.percentile_rank)}%` : "PV —"}
            </Text>
          </View>
        </View>
      ) : null}

      <View
        testID={`${testID}-chart`}
        accessible
        accessibilityRole="image"
        accessibilityLabel={a11ySummary}
        onLayout={handleLayout}
        style={styles.chartWrap}
      >
        <Svg testID={`${testID}-svg`} width={safeWidth} height={CHART_HEIGHT} viewBox={`0 0 ${safeWidth} ${CHART_HEIGHT}`}>
          {geometry.yTicks.map((tick, idx) => (
            <React.Fragment key={idx}>
              <Line x1={PAD_LEFT} y1={tick.y} x2={safeWidth - PAD_RIGHT} y2={tick.y} stroke={colors.border.chartSplitLine} strokeWidth={1} strokeDasharray="3 3" />
              <SvgText x={PAD_LEFT - 6} y={tick.y + 3} fill={colors.ink.subtle} fontSize={9.5} textAnchor="end">
                {tick.label}
              </SvgText>
            </React.Fragment>
          ))}

          {geometry.points.map((gp) => {
            if (!gp.lowSample) return null;
            const x0 = Math.max(PAD_LEFT, gp.x - geometry.slotW * 0.45);
            const w = Math.max(4, Math.min(geometry.slotW * 0.9, safeWidth - PAD_RIGHT - x0));
            return <Rect key={`w-${gp.idx}`} x={x0} y={PAD_TOP} width={w} height={plotH} fill={colors.risk.midSoft} fillOpacity={0.75} />;
          })}

          {geometry.bandPolygons.map((pts, idx) => (
            <Polygon key={`b-${idx}`} testID={idx === 0 ? `${testID}-band` : undefined} points={pts} fill={colors.brand.accentInk} fillOpacity={0.14} />
          ))}
          {geometry.medianSegments.map((pts, idx) => (
            <Polyline key={`m-${idx}`} points={pts} fill="none" stroke={colors.ink.subtle} strokeWidth={1.5} strokeDasharray="4 3" />
          ))}
          {geometry.companySegments.map((pts, idx) => (
            <Polyline key={`c-${idx}`} testID={idx === 0 ? `${testID}-company-line` : undefined} points={pts} fill="none" stroke={colors.brand.accentInk} strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round" />
          ))}

          {activeGeo ? (
            <Line x1={activeGeo.x} y1={PAD_TOP} x2={activeGeo.x} y2={PAD_TOP + plotH} stroke={colors.border.strong} strokeWidth={1} strokeDasharray="2 2" />
          ) : null}

          {geometry.points.map((gp) =>
            gp.compY !== null ? (
              <Circle
                key={`d-${gp.idx}`}
                cx={gp.x}
                cy={gp.compY}
                r={gp.idx === activeIdx ? 4.5 : 2.6}
                fill={colors.brand.accentInk}
                stroke={colors.surface.surface}
                strokeWidth={gp.idx === activeIdx ? 1.8 : 1}
              />
            ) : null,
          )}

          {xLabelIndices.map((idx) => {
            const gp = geometry.points[idx];
            if (!gp) return null;
            const anchor = idx === 0 ? "start" : idx === sorted.length - 1 ? "end" : "middle";
            return (
              <SvgText key={`x-${idx}`} x={gp.x} y={CHART_HEIGHT - 6} fill={colors.ink.subtle} fontSize={9.5} textAnchor={anchor}>
                {formatCompactPeriodVi(gp.pt.period_end_date, periodType)}
              </SvgText>
            );
          })}
        </Svg>

        <View style={[styles.hitOverlay, { left: PAD_LEFT, right: PAD_RIGHT }]}>
          {geometry.points.map((gp) => (
            <Pressable
              key={gp.pt.period_end_date}
              testID={`${testID}-point-${gp.idx}`}
              onPress={() => setSelectedPeriodDate(gp.pt.period_end_date)}
              accessibilityRole="button"
              accessibilityLabel={`Xem kỳ ${formatPeriodLabelVi(gp.pt.period_end_date, periodType)}: ${formatRatioByTypeVi(gp.pt.value, formatType)}`}
              style={styles.hitCol}
            />
          ))}
        </View>
      </View>

      <View style={[styles.legendRow, { gap: spacing[3] }]}>
        <View style={styles.legendItem}>
          <View style={[styles.lineSwatch, { backgroundColor: colors.brand.accentInk }]} />
          <Text style={[txt.cap, { color: colors.ink.muted }]}>{ticker}</Text>
        </View>
        <View style={styles.legendItem}>
          <View style={[styles.dashSwatch, { borderColor: colors.ink.subtle }]} />
          <Text style={[txt.cap, { color: colors.ink.muted }]}>Trung vị ngành</Text>
        </View>
        <View style={styles.legendItem}>
          <View style={[styles.bandSwatch, { backgroundColor: colors.brand.accentSoft, borderColor: colors.border.strong }]} />
          <Text style={[txt.cap, { color: colors.ink.muted }]}>Dải P25–P75</Text>
        </View>
      </View>

      {hasFallbackPeriods ? (
        <View
          testID={`${testID}-fallback-note`}
          style={[styles.box, { backgroundColor: colors.risk.midSoft, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: spacing["1_5"] }]}
        >
          <Text style={[txt.cap, { color: colors.risk.mid, lineHeight: typography.scale.caption.lineHeight }]}>
            Vùng nền vàng nhạt đánh dấu kỳ có mẫu đối chiếu dưới 5 DN hoặc mở rộng toàn thị trường cùng chuẩn mực.
          </Text>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  box: { borderCurve: "continuous" },
  hudRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 6 },
  chartWrap: { width: "100%", position: "relative", overflow: "hidden" },
  hitOverlay: { position: "absolute", top: 0, bottom: 0, flexDirection: "row" },
  hitCol: { flex: 1 },
  legendRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "center" },
  legendItem: { flexDirection: "row", alignItems: "center", gap: 5 },
  lineSwatch: { width: 12, height: 2.5 },
  dashSwatch: { width: 12, height: 0, borderTopWidth: 1.5, borderStyle: "dashed" },
  bandSwatch: { width: 12, height: 8, borderWidth: StyleSheet.hairlineWidth },
});
