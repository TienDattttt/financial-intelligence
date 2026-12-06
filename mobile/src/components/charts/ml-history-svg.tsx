import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Line, Path, Polyline, Text as SvgText } from "react-native-svg";

import type { MLScoreItem } from "@/api/queries/company";
import { RiskTierBadge } from "@/components";
import type { PeriodType } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatCompactPeriodVi,
  formatNumberVi,
  formatPercentVi,
  formatPeriodLabelVi,
} from "@/utils/format-vn";

export type MlHistoryChartMode = "altman" | "pd";

export interface MlHistorySvgProps {
  readonly mlScores: readonly MLScoreItem[];
  readonly periodType: PeriodType;
  readonly selectedPeriodEnd?: string | null;
  readonly onSelectPeriod?: (periodEndDate: string) => void;
  readonly testID?: string;
}

const CHART_HEIGHT = 170;
const FALLBACK_WIDTH = 308;
const PAD_LEFT = 42;
const PAD_RIGHT = 12;
const PAD_TOP = 14;
const PAD_BOTTOM = 24;
const ALTMAN_DISTRESS = 1.1;
const ALTMAN_SAFE = 2.6;

function isFiniteNum(v: number | null | undefined): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

export function MlHistorySvg({
  mlScores,
  periodType,
  selectedPeriodEnd,
  onSelectPeriod,
  testID = "s12-ml-history",
}: MlHistorySvgProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [canvasWidth, setCanvasWidth] = useState<number>(FALLBACK_WIDTH);
  const [mode, setMode] = useState<MlHistoryChartMode>("altman");

  const txt = useMemo(
    () => ({
      cap: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize },
      capSemi: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" as const },
      capBold: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" as const },
      monoCap: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize },
      body: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize },
    }),
    [typography],
  );

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 0 && Math.abs(nextW - canvasWidth) >= 2) setCanvasWidth(nextW);
  };

  const ordered = useMemo(
    () => [...mlScores].sort((a, b) => a.period_end_date.localeCompare(b.period_end_date)).slice(-12),
    [mlScores],
  );

  const activeIdx = useMemo(() => {
    if (ordered.length === 0) return -1;
    if (selectedPeriodEnd) {
      const idx = ordered.findIndex((m) => m.period_end_date === selectedPeriodEnd);
      if (idx >= 0) return idx;
    }
    return ordered.length - 1;
  }, [ordered, selectedPeriodEnd]);

  const activeItem = activeIdx >= 0 ? ordered[activeIdx] ?? null : null;
  const safeWidth = Number.isFinite(canvasWidth) && canvasWidth > PAD_LEFT + PAD_RIGHT + 40 ? canvasWidth : FALLBACK_WIDTH;
  const plotW = Math.max(60, safeWidth - PAD_LEFT - PAD_RIGHT);
  const plotH = CHART_HEIGHT - PAD_TOP - PAD_BOTTOM;

  const geometry = useMemo(() => {
    if (ordered.length === 0) return null;
    const rawValues = ordered.map((m) =>
      mode === "altman"
        ? isFiniteNum(m.altman_z_double_prime)
          ? m.altman_z_double_prime
          : null
        : isFiniteNum(m.calibrated_distress_prob)
          ? m.calibrated_distress_prob * 100
          : null,
    );
    const finiteVals = rawValues.filter((v): v is number => v !== null);
    if (finiteVals.length === 0) return null;

    let minY: number;
    let maxY: number;
    if (mode === "altman") {
      const dMin = Math.min(ALTMAN_DISTRESS - 0.5, ...finiteVals);
      const dMax = Math.max(ALTMAN_SAFE + 0.6, ...finiteVals);
      const pad = Math.max(0.3, (dMax - dMin) * 0.1);
      minY = dMin - pad;
      maxY = dMax + pad;
    } else {
      minY = 0;
      maxY = Math.min(100, Math.max(5, ...finiteVals) * 1.18);
    }
    const spanY = Math.max(1e-9, maxY - minY);
    const toX = (idx: number) =>
      ordered.length === 1
        ? Number((PAD_LEFT + plotW / 2).toFixed(2))
        : Number((PAD_LEFT + (idx / (ordered.length - 1)) * plotW).toFixed(2));
    const toY = (val: number) =>
      Number((PAD_TOP + (1 - Math.max(0, Math.min(1, (val - minY) / spanY))) * plotH).toFixed(2));

    const lineSegs: string[] = [];
    const areaPaths: string[] = [];
    let segCoords: { x: number; y: number }[] = [];
    const bottomY = Number((PAD_TOP + plotH).toFixed(2));

    const flushSeg = () => {
      if (segCoords.length >= 2) {
        lineSegs.push(segCoords.map((c) => `${c.x},${c.y}`).join(" "));
        const first = segCoords[0];
        const last = segCoords[segCoords.length - 1];
        if (first && last) {
          areaPaths.push(`M ${first.x} ${bottomY} ${segCoords.map((c) => `L ${c.x} ${c.y}`).join(" ")} L ${last.x} ${bottomY} Z`);
        }
      }
      segCoords = [];
    };

    const points = ordered.map((item, idx) => {
      const val = rawValues[idx] ?? null;
      const x = toX(idx);
      const y = val !== null ? toY(val) : null;
      if (y !== null) segCoords.push({ x, y });
      else flushSeg();
      return { item, idx, x, y, val };
    });
    flushSeg();

    const yTicks = [maxY, (minY + maxY) / 2, minY].map((v) => ({
      y: toY(v),
      label: mode === "altman" ? formatNumberVi(v, 1) : `${formatNumberVi(v, 0)}%`,
    }));
    return {
      points,
      lineSegs,
      areaPaths,
      yTicks,
      distressY: mode === "altman" ? toY(ALTMAN_DISTRESS) : null,
      safeY: mode === "altman" ? toY(ALTMAN_SAFE) : null,
    };
  }, [mode, ordered, plotH, plotW]);

  const resolveDotColor = (val: number | null): string => {
    if (val === null) return colors.ink.subtle;
    if (mode === "altman") {
      return val < ALTMAN_DISTRESS ? colors.risk.high : val <= ALTMAN_SAFE ? colors.risk.mid : colors.risk.low;
    }
    return val >= 20 ? colors.risk.high : val >= 8 ? colors.risk.mid : colors.risk.low;
  };

  const a11ySummary = useMemo(() => {
    if (!activeItem) return "Biểu đồ lịch sử mô hình định lượng: chưa có dữ liệu.";
    return `Biểu đồ lịch sử ${mode === "altman" ? "Altman Z″" : "Xác suất kiệt quệ 1 năm"} (${ordered.length} kỳ). Kỳ ${formatPeriodLabelVi(activeItem.period_end_date, activeItem.period_type ?? periodType)}: Z″ ${formatNumberVi(activeItem.altman_z_double_prime, 2)}, 1Y PD ${formatPercentVi(activeItem.calibrated_distress_prob, { decimals: 1 })}.`;
  }, [activeItem, mode, ordered.length, periodType]);

  const xLabelIndices = Array.from(new Set([0, Math.floor((ordered.length - 1) / 2), Math.max(0, ordered.length - 1)]));

  return (
    <View style={{ gap: spacing[2] }}>
      <View style={[styles.segmentedRow, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md }]}>
        {(
          [
            { key: "altman", label: "Altman Z″", a11y: "Xem chuỗi lịch sử điểm Altman Z phẩy kép" },
            { key: "pd", label: "XS kiệt quệ 1Y", a11y: "Xem chuỗi lịch sử xác suất kiệt quệ 1 năm" },
          ] as const
        ).map((tab) => {
          const active = mode === tab.key;
          return (
            <Pressable
              key={tab.key}
              testID={`${testID}-mode-${tab.key}`}
              onPress={() => setMode(tab.key)}
              accessibilityRole="tab"
              accessibilityLabel={tab.a11y}
              accessibilityState={{ selected: active }}
              style={[styles.segmentHalfBtn, { backgroundColor: active ? colors.brand.primary : "transparent", borderRadius: radius.sm }]}
            >
              <Text maxFontSizeMultiplier={1.4} style={[txt.capSemi, { color: active ? colors.brand.primaryForeground : colors.ink.muted }]}>
                {tab.label}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {activeItem ? (
        <View testID={`${testID}-hud`} style={[styles.hudBox, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md, paddingHorizontal: spacing["2_5"], paddingVertical: spacing[2] }]}>
          <View style={styles.flexOne}>
            <Text style={[txt.capBold, { color: colors.ink.primary }]}>
              {formatPeriodLabelVi(activeItem.period_end_date, activeItem.period_type ?? periodType)}
            </Text>
            <Text style={[txt.monoCap, { color: colors.ink.muted }]}>
              {`Z″ ${formatNumberVi(activeItem.altman_z_double_prime, 2)} · 1Y PD ${formatPercentVi(activeItem.calibrated_distress_prob, { decimals: 1 })}`}
            </Text>
          </View>
          <RiskTierBadge tier={activeItem.risk_tier} compact />
        </View>
      ) : null}

      {!geometry ? (
        <View testID={`${testID}-empty`} accessible accessibilityRole="text" accessibilityLabel={a11ySummary} style={[styles.emptyBox, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md, padding: spacing[3] }]}>
          <Text style={[txt.body, { color: colors.ink.muted, textAlign: "center" }]}>
            Chưa đủ chuỗi điểm mô hình định lượng cho chế độ xem này.
          </Text>
        </View>
      ) : (
        <View testID={`${testID}-chart`} accessible accessibilityRole="image" accessibilityLabel={a11ySummary} onLayout={handleLayout} style={styles.chartWrap}>
          <Svg testID={`${testID}-svg`} width={safeWidth} height={CHART_HEIGHT} viewBox={`0 0 ${safeWidth} ${CHART_HEIGHT}`}>
            {geometry.yTicks.map((tick, idx) => (
              <React.Fragment key={`yt-${idx}`}>
                <Line x1={PAD_LEFT} y1={tick.y} x2={safeWidth - PAD_RIGHT} y2={tick.y} stroke={colors.border.chartSplitLine} strokeWidth={1} strokeDasharray="3 3" />
                <SvgText x={PAD_LEFT - 6} y={tick.y + 3} fill={colors.ink.subtle} fontSize={9.5} textAnchor="end">
                  {tick.label}
                </SvgText>
              </React.Fragment>
            ))}
            {mode === "altman" && geometry.distressY !== null ? (
              <Line testID={`${testID}-threshold-distress`} x1={PAD_LEFT} y1={geometry.distressY} x2={safeWidth - PAD_RIGHT} y2={geometry.distressY} stroke={colors.risk.high} strokeWidth={1.25} strokeDasharray="4 3" />
            ) : null}
            {mode === "altman" && geometry.safeY !== null ? (
              <Line testID={`${testID}-threshold-safe`} x1={PAD_LEFT} y1={geometry.safeY} x2={safeWidth - PAD_RIGHT} y2={geometry.safeY} stroke={colors.risk.low} strokeWidth={1.25} strokeDasharray="4 3" />
            ) : null}
            {mode === "pd" ? geometry.areaPaths.map((d, idx) => <Path key={`a-${idx}`} d={d} fill={colors.risk.high} fillOpacity={0.12} />) : null}
            {geometry.lineSegs.map((pts, idx) => (
              <Polyline key={`l-${idx}`} points={pts} fill="none" stroke={mode === "altman" ? colors.brand.accentInk : colors.risk.high} strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round" />
            ))}
            {geometry.points.map((gp) =>
              gp.y !== null ? (
                <React.Fragment key={`pt-${gp.idx}`}>
                  {gp.idx === activeIdx ? <Circle cx={gp.x} cy={gp.y} r={7} fill={resolveDotColor(gp.val)} fillOpacity={0.22} /> : null}
                  <Circle cx={gp.x} cy={gp.y} r={gp.idx === activeIdx ? 4.4 : 3} fill={resolveDotColor(gp.val)} stroke={colors.surface.surface} strokeWidth={1.4} />
                </React.Fragment>
              ) : null,
            )}
            {xLabelIndices.map((idx) => {
              const gp = geometry.points[idx];
              if (!gp) return null;
              const anchor = idx === 0 ? "start" : idx === ordered.length - 1 ? "end" : "middle";
              return (
                <SvgText key={`xl-${idx}`} x={gp.x} y={CHART_HEIGHT - 6} fill={colors.ink.subtle} fontSize={9.5} textAnchor={anchor}>
                  {formatCompactPeriodVi(gp.item.period_end_date, gp.item.period_type ?? periodType)}
                </SvgText>
              );
            })}
          </Svg>

          <View style={[styles.hitOverlay, { left: PAD_LEFT, right: PAD_RIGHT }]}>
            {geometry.points.map((gp) => (
              <Pressable
                key={gp.item.period_end_date}
                testID={`${testID}-point-${gp.idx}`}
                onPress={() => onSelectPeriod?.(gp.item.period_end_date)}
                accessibilityRole="button"
                accessibilityLabel={`Chọn kỳ ${formatPeriodLabelVi(gp.item.period_end_date, gp.item.period_type ?? periodType)} để xem giải trình SHAP`}
                style={styles.hitCol}
              />
            ))}
          </View>
        </View>
      )}

      <Text style={[txt.cap, TABULAR_NUMS_STYLE, { color: colors.ink.subtle, textAlign: "center" }]}>
        {mode === "altman"
          ? "Ngưỡng Altman Z″: < 1,10 Nguy cơ (đỏ) · > 2,60 An toàn (xanh) · Chạm kỳ để lọc SHAP"
          : "Xác suất kiệt quệ hiệu chỉnh 12 tháng · Chạm kỳ trên biểu đồ để xem nguyên nhân SHAP"}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  segmentedRow: { flexDirection: "row", borderWidth: 1, padding: 2, gap: 2, borderCurve: "continuous" },
  segmentHalfBtn: { flex: 1, alignItems: "center", justifyContent: "center", paddingVertical: 6, paddingHorizontal: 8 },
  hudBox: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8, borderCurve: "continuous" },
  emptyBox: { borderCurve: "continuous" },
  chartWrap: { width: "100%", position: "relative", overflow: "hidden" },
  hitOverlay: { position: "absolute", top: 0, bottom: 0, flexDirection: "row" },
  hitCol: { flex: 1 },
});
