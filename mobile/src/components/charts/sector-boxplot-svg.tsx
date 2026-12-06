import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Line, Polygon, Rect } from "react-native-svg";

import type { CompanyBenchmarksResponse } from "@/api/queries/company";
import { sanitizeTextVi } from "@/compliance/legal";
import { ChevronRightIcon } from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatIntegerVi, formatRatioByTypeVi } from "@/utils/format-vn";

export type PeerRankingItem = CompanyBenchmarksResponse["peer_ranking"][number];

export interface SectorBoxPlotStats {
  readonly fiveNumber: readonly [number, number, number, number, number];
  readonly minObserved: number;
  readonly maxObserved: number;
  readonly sampleCount: number;
  readonly peerValues: readonly number[];
}

export interface SectorBoxPlotSvgProps {
  readonly ticker: string;
  readonly metricLabel: string;
  readonly formatType?: string | null;
  readonly companyValue?: number | null;
  readonly peerP25?: number | null;
  readonly peerMedian?: number | null;
  readonly peerP75?: number | null;
  readonly peerRanking: readonly PeerRankingItem[];
  readonly peerGroupLevel?: string | null;
  readonly peerCount?: number;
  readonly onOpenPeerTicker?: (ticker: string) => void;
  readonly testID?: string;
}

const CHART_HEIGHT = 68;
const FALLBACK_WIDTH = 308;
const PAD_X = 14;

function isFiniteNum(v: number | null | undefined): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

function quantile(sorted: readonly number[], p: number): number {
  if (sorted.length === 0) return 0;
  if (sorted.length === 1) return sorted[0] ?? 0;
  const pos = (sorted.length - 1) * p;
  const base = Math.floor(pos);
  const rest = pos - base;
  const cur = sorted[base] ?? 0;
  const next = sorted[base + 1];
  return next !== undefined ? cur + rest * (next - cur) : cur;
}

export function computeBoxPlotStats(
  peerRanking: readonly PeerRankingItem[],
  fallback?: { readonly peerP25?: number | null; readonly peerMedian?: number | null; readonly peerP75?: number | null },
): SectorBoxPlotStats | null {
  const vals = peerRanking
    .map((p) => p.value)
    .filter((v): v is number => isFiniteNum(v))
    .sort((a, b) => a - b);

  if (vals.length >= 3) {
    const q1 = quantile(vals, 0.25);
    const median = quantile(vals, 0.5);
    const q3 = quantile(vals, 0.75);
    const iqr = q3 - q1;
    const inFence = vals.filter((v) => v >= q1 - 1.5 * iqr && v <= q3 + 1.5 * iqr);
    const lowerW = inFence[0] ?? vals[0] ?? q1;
    const upperW = inFence[inFence.length - 1] ?? vals[vals.length - 1] ?? q3;
    return {
      fiveNumber: [lowerW, q1, median, q3, upperW],
      minObserved: vals[0] ?? lowerW,
      maxObserved: vals[vals.length - 1] ?? upperW,
      sampleCount: vals.length,
      peerValues: vals,
    };
  }
  if (isFiniteNum(fallback?.peerP25) && isFiniteNum(fallback?.peerMedian) && isFiniteNum(fallback?.peerP75)) {
    return {
      fiveNumber: [fallback.peerP25, fallback.peerP25, fallback.peerMedian, fallback.peerP75, fallback.peerP75],
      minObserved: fallback.peerP25,
      maxObserved: fallback.peerP75,
      sampleCount: vals.length,
      peerValues: vals,
    };
  }
  return null;
}

function formatCohortLabel(level: string | null | undefined, count: number): string {
  const n = count > 0 ? `${formatIntegerVi(count)} DN` : "";
  if (level === "ICB_LEVEL_3") return n ? `ICB cấp 3 · ${n}` : "ICB cấp 3";
  if (level === "ICB_LEVEL_2") return n ? `ICB cấp 2 · ${n}` : "ICB cấp 2";
  if (level === "REGIME_FALLBACK") return n ? `Toàn thị trường · ${n}` : "Toàn thị trường";
  return n ? `Nhóm cùng ngành · ${n}` : "Nhóm cùng ngành";
}

function selectCompactRankingRows(
  peerRanking: readonly PeerRankingItem[],
  ticker: string,
): { readonly rank: number; readonly item: PeerRankingItem; readonly isSelf: boolean }[] {
  const target = ticker.trim().toUpperCase();
  const indexed = peerRanking.map((item, idx) => ({
    rank: idx + 1,
    item,
    isSelf: (item.ticker ?? "").trim().toUpperCase() === target,
  }));
  if (indexed.length <= 6) return indexed;
  const picked = new Set<number>([0, 1, 2]);
  const selfIdx = indexed.findIndex((e) => e.isSelf);
  if (selfIdx >= 0) {
    if (selfIdx > 0) picked.add(selfIdx - 1);
    picked.add(selfIdx);
    if (selfIdx + 1 < indexed.length) picked.add(selfIdx + 1);
  }
  return Array.from(picked)
    .sort((a, b) => a - b)
    .map((idx) => indexed[idx])
    .filter((row): row is NonNullable<typeof row> => Boolean(row));
}

export function SectorBoxPlotSvg({
  ticker,
  metricLabel,
  formatType = "NUMBER",
  companyValue,
  peerP25,
  peerMedian,
  peerP75,
  peerRanking,
  peerGroupLevel,
  peerCount = 0,
  onOpenPeerTicker,
  testID = "s10-sector-boxplot",
}: SectorBoxPlotSvgProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [canvasWidth, setCanvasWidth] = useState<number>(FALLBACK_WIDTH);

  const txt = useMemo(
    () => ({
      cap: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize },
      capSemi: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" as const },
      monoCap: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize },
      monoBold: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" as const },
      body: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize },
    }),
    [typography],
  );

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 0 && Math.abs(nextW - canvasWidth) >= 2) setCanvasWidth(nextW);
  };

  const stats = useMemo(
    () => computeBoxPlotStats(peerRanking, { peerP25, peerMedian, peerP75 }),
    [peerMedian, peerP25, peerP75, peerRanking],
  );
  const compactRows = useMemo(() => selectCompactRankingRows(peerRanking, ticker), [peerRanking, ticker]);

  const safeWidth = Number.isFinite(canvasWidth) && canvasWidth > PAD_X * 2 + 40 ? canvasWidth : FALLBACK_WIDTH;
  const usableW = Math.max(60, safeWidth - PAD_X * 2);

  const positions = useMemo(() => {
    if (!stats) return null;
    const [lowW, q1, med, q3, highW] = stats.fiveNumber;
    const domainPts = [stats.minObserved, stats.maxObserved, lowW, highW];
    if (isFiniteNum(companyValue)) domainPts.push(companyValue);
    const rawMin = Math.min(...domainPts);
    const rawMax = Math.max(...domainPts);
    const rawSpan = rawMax - rawMin;
    const pad = !Number.isFinite(rawSpan) || rawSpan <= 1e-9 ? Math.max(Math.abs(rawMin) * 0.2, 0.5) : rawSpan * 0.08;
    const min = rawMin - pad;
    const span = Math.max(1e-9, rawMax + pad - min);
    const toX = (val: number) => Number((PAD_X + Math.max(0, Math.min(1, (val - min) / span)) * usableW).toFixed(2));
    const stride = Math.max(1, Math.ceil(stats.peerValues.length / 36));
    return {
      lowX: toX(lowW),
      q1X: toX(q1),
      medX: toX(med),
      q3X: toX(q3),
      highX: toX(highW),
      companyX: isFiniteNum(companyValue) ? toX(companyValue) : null,
      sampledDots: stats.peerValues.filter((_, idx) => idx % stride === 0).map(toX),
      q1,
      med,
      q3,
    };
  }, [companyValue, stats, usableW]);

  const cohortCaption = formatCohortLabel(peerGroupLevel, peerCount || stats?.sampleCount || 0);
  const a11ySummary = stats
    ? `Biểu đồ phân phối ngành ${metricLabel} (${cohortCaption}): ${ticker} ${formatRatioByTypeVi(companyValue, formatType)}, P25 ${formatRatioByTypeVi(stats.fiveNumber[1], formatType)}, trung vị ${formatRatioByTypeVi(stats.fiveNumber[2], formatType)}, P75 ${formatRatioByTypeVi(stats.fiveNumber[3], formatType)}.`
    : `Chưa đủ mẫu ngành để dựng Box Plot cho ${metricLabel}.`;

  if (!stats || !positions) {
    return (
      <View
        testID={`${testID}-empty`}
        accessible
        accessibilityRole="text"
        accessibilityLabel={a11ySummary}
        style={[styles.box, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md, padding: spacing[3] }]}
      >
        <Text style={[txt.body, { color: colors.ink.muted, textAlign: "center" }]}>
          Chưa đủ mẫu cùng ngành để dựng phân phối Box Plot.
        </Text>
      </View>
    );
  }

  const midY = CHART_HEIGHT / 2;
  const boxH = 22;
  const boxStart = Math.min(positions.q1X, positions.q3X);
  const boxW = Math.max(6, Math.abs(positions.q3X - positions.q1X));
  const diamondPts =
    positions.companyX !== null
      ? `${positions.companyX},${midY - 7} ${positions.companyX + 7},${midY} ${positions.companyX},${midY + 7} ${positions.companyX - 7},${midY}`
      : null;

  return (
    <View style={{ gap: spacing[2] }}>
      <View style={styles.rowBetween}>
        <Text style={[txt.capSemi, { color: colors.ink.muted }]}>{`${cohortCaption} · Râu Tukey 1,5×IQR`}</Text>
        <Text selectable style={[txt.monoBold, { color: colors.brand.accentInk }]}>
          {`${ticker}: ${formatRatioByTypeVi(companyValue, formatType)}`}
        </Text>
      </View>

      <View testID={`${testID}-chart`} accessible accessibilityRole="image" accessibilityLabel={a11ySummary} onLayout={handleLayout} style={styles.chartWrap}>
        <Svg testID={`${testID}-svg`} width={safeWidth} height={CHART_HEIGHT} viewBox={`0 0 ${safeWidth} ${CHART_HEIGHT}`}>
          <Line x1={PAD_X} y1={midY} x2={safeWidth - PAD_X} y2={midY} stroke={colors.border.chartSplitLine} strokeWidth={1} />
          <Line x1={positions.lowX} y1={midY} x2={positions.highX} y2={midY} stroke={colors.ink.subtle} strokeWidth={1.5} />
          <Line x1={positions.lowX} y1={midY - 8} x2={positions.lowX} y2={midY + 8} stroke={colors.ink.subtle} strokeWidth={1.5} />
          <Line x1={positions.highX} y1={midY - 8} x2={positions.highX} y2={midY + 8} stroke={colors.ink.subtle} strokeWidth={1.5} />
          {positions.sampledDots.map((dx, idx) => (
            <Circle key={`p-${idx}`} cx={dx} cy={midY + (idx % 2 === 0 ? -15 : 15)} r={2.4} fill={colors.ink.subtle} fillOpacity={0.45} />
          ))}
          <Rect testID={`${testID}-iqr-box`} x={boxStart} y={midY - boxH / 2} width={boxW} height={boxH} rx={4} ry={4} fill={colors.brand.accentSoft} stroke={colors.ink.subtle} strokeWidth={1.4} />
          <Line testID={`${testID}-median-line`} x1={positions.medX} y1={midY - boxH / 2} x2={positions.medX} y2={midY + boxH / 2} stroke={colors.ink.primary} strokeWidth={2} />
          {diamondPts ? (
            <Polygon testID={`${testID}-company-diamond`} points={diamondPts} fill={colors.brand.accentInk} stroke={colors.surface.surface} strokeWidth={1.5} />
          ) : null}
        </Svg>
      </View>

      <View style={styles.rowBetween}>
        <Text style={[txt.monoCap, { color: colors.ink.muted }]}>{`P25 ${formatRatioByTypeVi(positions.q1, formatType)}`}</Text>
        <Text style={[txt.monoBold, { color: colors.ink.primary }]}>{`TV ${formatRatioByTypeVi(positions.med, formatType)}`}</Text>
        <Text style={[txt.monoCap, { color: colors.ink.muted }]}>{`P75 ${formatRatioByTypeVi(positions.q3, formatType)}`}</Text>
      </View>

      {compactRows.length > 0 ? (
        <View testID={`${testID}-peer-ranking`} style={[styles.rankingGroup, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md }]}>
          {compactRows.map(({ rank, item, isSelf }, idx) => {
            const peerTicker = (item.ticker ?? "").trim().toUpperCase();
            const isLast = idx === compactRows.length - 1;
            const canTap = Boolean(onOpenPeerTicker && peerTicker && !isSelf);
            const content = (
              <>
                <Text style={[txt.monoCap, { color: colors.ink.subtle, minWidth: 24 }]}>{`#${rank}`}</Text>
                <Text style={[txt.monoBold, { color: isSelf ? colors.brand.accentInk : colors.ink.primary, minWidth: 42 }]}>{peerTicker || "—"}</Text>
                <Text numberOfLines={1} style={[txt.cap, { color: colors.ink.muted, flex: 1, minWidth: 0 }]}>
                  {sanitizeTextVi(item.company_name_vn, "DN cùng ngành")}
                </Text>
                <Text style={[isSelf ? txt.monoBold : txt.monoCap, { color: colors.ink.primary, fontWeight: isSelf ? "700" : "600" }]}>
                  {formatRatioByTypeVi(item.value, formatType)}
                </Text>
                {canTap ? <ChevronRightIcon size={13} color={colors.ink.subtle} /> : null}
              </>
            );
            const rowStyle = [
              styles.rankingRow,
              {
                backgroundColor: isSelf ? colors.brand.accentSoft : "transparent",
                borderBottomColor: colors.border.default,
                borderBottomWidth: isLast ? 0 : StyleSheet.hairlineWidth,
                paddingHorizontal: spacing["2_5"],
                paddingVertical: spacing[2],
              },
            ];
            return canTap && onOpenPeerTicker ? (
              <Pressable
                key={`${peerTicker}-${rank}`}
                testID={`${testID}-peer-${peerTicker}`}
                onPress={() => onOpenPeerTicker(peerTicker)}
                accessibilityRole="button"
                accessibilityLabel={`Mở hồ sơ doanh nghiệp ${peerTicker}, xếp hạng ${rank}`}
                style={({ pressed }) => [...rowStyle, pressed ? { backgroundColor: colors.surface.surfaceHover } : null]}
              >
                {content}
              </Pressable>
            ) : (
              <View key={`${peerTicker}-${rank}`} style={rowStyle}>{content}</View>
            );
          })}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  box: { borderCurve: "continuous" },
  rowBetween: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 6 },
  chartWrap: { width: "100%", overflow: "hidden" },
  rankingGroup: { borderCurve: "continuous", overflow: "hidden" },
  rankingRow: { flexDirection: "row", alignItems: "center", gap: 6 },
});
