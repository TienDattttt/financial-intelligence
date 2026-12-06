import React, { useMemo, useState } from "react";
import {
  Pressable,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
  type LayoutChangeEvent,
} from "react-native";
import Svg, { Rect } from "react-native-svg";

import type { SectorRiskItem } from "@/api/queries/overview";
import { sanitizeTextVi } from "@/compliance/legal";
import { Button } from "@/components/button";
import { SegmentedTabs, type TabOption } from "@/components/segmented-tabs";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatNumberVi,
  formatPercentVi,
} from "@/utils/format-vn";
import { triggerFilterToggleHaptic, triggerTabSwitchHaptic } from "@/utils/haptics";

export type SectorHeatmapMetric = "distress_prob" | "distress_zone_pct" | "avg_red_flags";
export type SectorChartMode = "treemap" | "ranked";
export type SectorTreemapSizeBy = "issuers" | "debt";
export type QuintileKey = "q1" | "q2" | "q3" | "q4" | "q5";

const METRIC_OPTIONS: readonly TabOption<SectorHeatmapMetric>[] = [
  { key: "distress_prob", label: "XS kiệt quệ", testID: "sector-heatmap-metric-distress_prob", accessibilityLabel: "Xác suất kiệt quệ trung vị" },
  { key: "distress_zone_pct", label: "% Nguy cơ", testID: "sector-heatmap-metric-distress_zone_pct", accessibilityLabel: "Tỷ lệ doanh nghiệp vùng nguy cơ" },
  { key: "avg_red_flags", label: "Cờ đỏ TB", testID: "sector-heatmap-metric-avg_red_flags", accessibilityLabel: "Số cờ đỏ trung bình mỗi doanh nghiệp" },
];

const QUINTILE_LABELS_VI: Record<QuintileKey, string> = {
  q1: "Rủi ro rất cao",
  q2: "Rủi ro cao",
  q3: "Trung bình",
  q4: "Rủi ro thấp",
  q5: "An toàn nhất",
};

const LEGEND_ITEMS: readonly { readonly key: QuintileKey; readonly label: string }[] = [
  { key: "q5", label: "Thấp" },
  { key: "q4", label: "Ổn định" },
  { key: "q3", label: "Trung bình" },
  { key: "q2", label: "Cao" },
  { key: "q1", label: "Rất cao" },
];

const TREEMAP_GAP = 3;

export interface SectorHeatmapSvgProps {
  readonly sectors: readonly SectorRiskItem[];
  readonly onSelectSector: (icbCodeLevel2: string) => void;
  readonly testID?: string;
}

interface SquarifyNode<T> {
  readonly item: T;
  readonly weight: number;
}
interface SquarifyRect<T> {
  readonly item: T;
  readonly x: number;
  readonly y: number;
  readonly w: number;
  readonly h: number;
}
interface ComputedTile {
  readonly sector: SectorRiskItem;
  readonly sectorName: string;
  readonly x: number;
  readonly y: number;
  readonly w: number;
  readonly h: number;
  readonly isMissing: boolean;
  readonly quintile: QuintileKey | null;
  readonly quintileColor: string;
  readonly metricDisplay: string;
  readonly sizeSubLabel: string;
  readonly accessibilityText: string;
}

function getRawMetricValue(sector: SectorRiskItem, metric: SectorHeatmapMetric): number | null {
  if (metric === "distress_prob") {
    const p = sector.median_distress_prob;
    return typeof p === "number" && Number.isFinite(p) ? p : null;
  }
  if (metric === "distress_zone_pct") {
    return sector.issuer_count > 0 ? sector.distress_zone_count / sector.issuer_count : 0;
  }
  return Number.isFinite(sector.avg_red_flags) ? sector.avg_red_flags : 0;
}

function classifyQuintileFallback(value: number, metric: SectorHeatmapMetric): QuintileKey {
  if (metric === "distress_prob") {
    return value >= 0.2 ? "q1" : value >= 0.12 ? "q2" : value >= 0.06 ? "q3" : value >= 0.025 ? "q4" : "q5";
  }
  if (metric === "distress_zone_pct") {
    return value >= 0.3 ? "q1" : value >= 0.18 ? "q2" : value >= 0.08 ? "q3" : value > 0 ? "q4" : "q5";
  }
  return value >= 1.5 ? "q1" : value >= 1.0 ? "q2" : value >= 0.6 ? "q3" : value >= 0.25 ? "q4" : "q5";
}

function assignQuintiles(
  sectors: readonly SectorRiskItem[],
  metric: SectorHeatmapMetric,
): Map<string, QuintileKey | null> {
  const result = new Map<string, QuintileKey | null>();
  const validEntries = sectors
    .map((sector) => ({ code: sector.icb_code_level2, val: getRawMetricValue(sector, metric) }))
    .filter((entry): entry is { code: string; val: number } => entry.val !== null)
    .sort((a, b) => a.val - b.val);

  for (const sector of sectors) {
    if (!validEntries.some((entry) => entry.code === sector.icb_code_level2)) {
      result.set(sector.icb_code_level2, null);
    }
  }
  if (validEntries.length === 0) return result;

  const minVal = validEntries[0].val;
  const maxVal = validEntries[validEntries.length - 1].val;
  if (validEntries.length === 1 || minVal === maxVal) {
    for (const entry of validEntries) {
      result.set(entry.code, classifyQuintileFallback(entry.val, metric));
    }
    return result;
  }

  const count = validEntries.length;
  validEntries.forEach((entry, index) => {
    const ratio = index / (count - 1);
    const q: QuintileKey =
      ratio >= 0.8 ? "q1" : ratio >= 0.6 ? "q2" : ratio >= 0.4 ? "q3" : ratio >= 0.2 ? "q4" : "q5";
    result.set(entry.code, q);
  });
  return result;
}

function formatMetricDisplay(value: number | null, metric: SectorHeatmapMetric): string {
  if (value === null) return "—";
  return metric === "avg_red_flags"
    ? formatNumberVi(value, 2)
    : formatPercentVi(value, { decimals: 1 });
}

export function formatCompactDebtVi(vndValue: number | null | undefined): string {
  if (typeof vndValue !== "number" || !Number.isFinite(vndValue) || vndValue <= 0) return "—";
  const billions = vndValue / 1_000_000_000;
  if (billions >= 1000) return `${formatNumberVi(billions / 1000, 1)} N tỷ`;
  if (billions >= 10) return `${formatIntegerVi(billions)} tỷ`;
  return `${formatNumberVi(billions, 1)} tỷ`;
}

/**
 * Bruls–Huizing–van Wijk squarified treemap layout over [0..width] x [0..height].
 */
function computeSquarifiedLayout<T>(
  nodes: readonly SquarifyNode<T>[],
  width: number,
  height: number,
): SquarifyRect<T>[] {
  if (nodes.length === 0 || width <= 0 || height <= 0) return [];
  const sorted = [...nodes].sort((a, b) => b.weight - a.weight);
  const rawTotal = sorted.reduce((acc, n) => acc + Math.max(0, n.weight), 0);
  if (rawTotal <= 0) return [];

  const floorWeight = rawTotal * 0.018;
  const floored = sorted.map((n) => ({ item: n.item, weight: Math.max(n.weight, floorWeight) }));
  const totalWeight = floored.reduce((acc, n) => acc + n.weight, 0);
  const totalArea = width * height;
  const scaled = floored.map((n) => ({ item: n.item, area: (n.weight / totalWeight) * totalArea }));

  const results: SquarifyRect<T>[] = [];
  let rx = 0;
  let ry = 0;
  let rw = width;
  let rh = height;

  const worstAspect = (row: readonly { area: number }[], side: number): number => {
    if (row.length === 0 || side <= 0) return Infinity;
    let sum = 0;
    let minA = Infinity;
    let maxA = 0;
    for (const entry of row) {
      sum += entry.area;
      if (entry.area < minA) minA = entry.area;
      if (entry.area > maxA) maxA = entry.area;
    }
    if (sum <= 0 || minA <= 0) return Infinity;
    const s2 = side * side;
    return Math.max((s2 * maxA) / (sum * sum), (sum * sum) / (s2 * minA));
  };

  const layoutRow = (row: readonly { item: T; area: number }[]) => {
    const rowSum = row.reduce((acc, entry) => acc + entry.area, 0);
    if (rowSum <= 0 || rw <= 0 || rh <= 0) return;
    if (rw >= rh) {
      const stripW = Math.min(rw, rowSum / rh);
      let cursorY = ry;
      row.forEach((entry, idx) => {
        const tileH = idx === row.length - 1 ? Math.max(0, ry + rh - cursorY) : Math.max(0, entry.area / Math.max(1, stripW));
        results.push({ item: entry.item, x: rx, y: cursorY, w: stripW, h: tileH });
        cursorY += tileH;
      });
      rx += stripW;
      rw = Math.max(0, rw - stripW);
    } else {
      const stripH = Math.min(rh, rowSum / rw);
      let cursorX = rx;
      row.forEach((entry, idx) => {
        const tileW = idx === row.length - 1 ? Math.max(0, rx + rw - cursorX) : Math.max(0, entry.area / Math.max(1, stripH));
        results.push({ item: entry.item, x: cursorX, y: ry, w: tileW, h: stripH });
        cursorX += tileW;
      });
      ry += stripH;
      rh = Math.max(0, rh - stripH);
    }
  };

  let currentRow: { item: T; area: number }[] = [];
  for (const next of scaled) {
    const shortSide = Math.min(rw, rh);
    if (currentRow.length === 0) {
      currentRow.push(next);
      continue;
    }
    if (worstAspect([...currentRow, next], shortSide) <= worstAspect(currentRow, shortSide)) {
      currentRow.push(next);
    } else {
      layoutRow(currentRow);
      currentRow = [next];
    }
  }
  if (currentRow.length > 0) layoutRow(currentRow);
  return results;
}

export function SectorHeatmapSvg({
  sectors,
  onSelectSector,
  testID,
}: SectorHeatmapSvgProps): React.ReactElement {
  const { width: windowWidth } = useWindowDimensions();
  const { colors, radius, spacing, typography } = useTheme();

  const hasAnyDistressProb = useMemo(
    () => sectors.some((s) => typeof s.median_distress_prob === "number" && Number.isFinite(s.median_distress_prob)),
    [sectors],
  );
  const [chartMode, setChartMode] = useState<SectorChartMode>("treemap");
  const [sizeBy, setSizeBy] = useState<SectorTreemapSizeBy>("issuers");
  const [userSelectedMetric, setUserSelectedMetric] = useState<SectorHeatmapMetric | null>(null);
  const [inspectedCode, setInspectedCode] = useState<string | null>(null);

  const metric: SectorHeatmapMetric =
    userSelectedMetric ?? (hasAnyDistressProb ? "distress_prob" : "distress_zone_pct");

  const fallbackCanvasWidth = Math.max(
    260,
    windowWidth - spacing.semantic.gutterStandard390 * 2 - spacing.semantic.cardPadding * 2,
  );
  const [measuredWidth, setMeasuredWidth] = useState<number>(fallbackCanvasWidth);

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextWidth = Math.floor(event.nativeEvent.layout.width);
    if (nextWidth > 0 && Math.abs(nextWidth - measuredWidth) >= 2) {
      setMeasuredWidth(nextWidth);
    }
  };

  const canvasWidth = measuredWidth > 0 ? measuredWidth : fallbackCanvasWidth;
  const activeSectors = useMemo(() => sectors.filter((s) => s.issuer_count > 0), [sectors]);

  const sortedSectors = useMemo(
    () =>
      [...activeSectors].sort((a, b) => {
        const aVal = getRawMetricValue(a, metric);
        const bVal = getRawMetricValue(b, metric);
        if (aVal === null && bVal === null) return b.issuer_count - a.issuer_count;
        if (aVal === null) return 1;
        if (bVal === null) return -1;
        return bVal !== aVal ? bVal - aVal : b.issuer_count - a.issuer_count;
      }),
    [activeSectors, metric],
  );

  const quintileMap = useMemo(() => assignQuintiles(activeSectors, metric), [activeSectors, metric]);

  const inspectedSector = useMemo<SectorRiskItem | null>(() => {
    if (sortedSectors.length === 0) return null;
    if (inspectedCode) {
      const found = sortedSectors.find((s) => s.icb_code_level2 === inspectedCode);
      if (found) return found;
    }
    return sortedSectors[0] ?? null;
  }, [inspectedCode, sortedSectors]);

  const activeInspectedCode = inspectedSector?.icb_code_level2 ?? null;
  const metricNameVi =
    metric === "distress_prob"
      ? "Xác suất kiệt quệ trung vị"
      : metric === "distress_zone_pct"
        ? "Tỷ lệ vùng nguy cơ"
        : "Số cờ đỏ trung bình";

  const treemapHeight = activeSectors.length <= 6 ? 248 : activeSectors.length <= 12 ? 316 : 376;
  const hasAnyDebt = useMemo(
    () => activeSectors.some((s) => Number.isFinite(s.total_debt_sum) && s.total_debt_sum > 0),
    [activeSectors],
  );

  const tiles = useMemo<readonly ComputedTile[]>(() => {
    const useDebtWeight = sizeBy === "debt" && hasAnyDebt;
    const nodes: SquarifyNode<SectorRiskItem>[] = activeSectors.map((sector) => ({
      item: sector,
      weight: useDebtWeight ? Math.max(0, sector.total_debt_sum) : Math.max(1, sector.issuer_count),
    }));
    return computeSquarifiedLayout(nodes, canvasWidth, treemapHeight).map((rect) => {
      const sector = rect.item;
      const rawVal = getRawMetricValue(sector, metric);
      const quintile = quintileMap.get(sector.icb_code_level2) ?? null;
      const quintileColor = quintile ? colors.quintile[quintile] : colors.surface.surfaceMuted;
      const metricDisplay = formatMetricDisplay(rawVal, metric);
      const sectorName = sanitizeTextVi(sector.icb_name_level2, sector.icb_code_level2);
      const quintileDesc = quintile ? QUINTILE_LABELS_VI[quintile] : "Chưa có dữ liệu";
      return {
        sector,
        sectorName,
        x: rect.x + TREEMAP_GAP / 2,
        y: rect.y + TREEMAP_GAP / 2,
        w: Math.max(16, rect.w - TREEMAP_GAP),
        h: Math.max(16, rect.h - TREEMAP_GAP),
        isMissing: rawVal === null,
        quintile,
        quintileColor,
        metricDisplay,
        sizeSubLabel:
          sizeBy === "debt"
            ? formatCompactDebtVi(sector.total_debt_sum)
            : `${formatIntegerVi(sector.issuer_count)} DN`,
        accessibilityText: `Ngành ${sectorName}, ${formatIntegerVi(sector.issuer_count)} doanh nghiệp, ${metricNameVi} ${metricDisplay}, ${quintileDesc}. Chạm để xem tóm tắt hoặc lọc theo ngành.`,
      };
    });
  }, [activeSectors, canvasWidth, colors.quintile, colors.surface.surfaceMuted, hasAnyDebt, metric, metricNameVi, quintileMap, sizeBy, treemapHeight]);

  const maxRankedMetric = useMemo(() => {
    let maxVal = 0;
    for (const s of sortedSectors) {
      const v = getRawMetricValue(s, metric);
      if (v !== null && v > maxVal) maxVal = v;
    }
    return maxVal > 0 ? maxVal : 1;
  }, [metric, sortedSectors]);

  const handleSectorPress = (sectorCode: string) => {
    void triggerFilterToggleHaptic();
    if (activeInspectedCode === sectorCode) {
      onSelectSector(sectorCode);
      return;
    }
    setInspectedCode(sectorCode);
  };

  const maxCellScale = typography.numericRules.dynamicType.tableCellMaxScale;
  const inspectedQuintile = inspectedSector
    ? quintileMap.get(inspectedSector.icb_code_level2) ?? null
    : null;
  const inspectedDotColor = inspectedQuintile
    ? colors.quintile[inspectedQuintile]
    : colors.ink.subtle;

  const inspectStats = inspectedSector
    ? [
        { label: "Nợ vay", value: formatCompactDebtVi(inspectedSector.total_debt_sum), color: colors.ink.primary },
        {
          label: "Vùng nguy cơ",
          value: `${formatIntegerVi(inspectedSector.distress_zone_count)}/${formatIntegerVi(inspectedSector.issuer_count)}`,
          color: inspectedSector.distress_zone_count > 0 ? colors.risk.high : colors.ink.primary,
        },
        {
          label: "Nghi vấn LN",
          value: formatIntegerVi(inspectedSector.beneish_flagged_count),
          color: inspectedSector.beneish_flagged_count > 0 ? colors.risk.mid : colors.ink.primary,
        },
        {
          label: "≥2 cờ đỏ",
          value: formatIntegerVi(inspectedSector.high_red_flag_count),
          color: inspectedSector.high_red_flag_count > 0 ? colors.risk.high : colors.ink.primary,
        },
      ]
    : [];

  return (
    <View testID={testID ?? "sector-heatmap-container"} style={{ gap: spacing[2] }}>
      <View style={[styles.toolbarRow, { gap: spacing[2] }]}>
        <View
          accessibilityRole="tablist"
          style={[styles.miniPillGroup, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md }]}
        >
          {(
            [
              { key: "treemap", label: "Bản đồ", testId: "sector-heatmap-mode-treemap" },
              { key: "ranked", label: "Xếp hạng", testId: "sector-heatmap-mode-ranked" },
            ] as const
          ).map((opt) => {
            const active = chartMode === opt.key;
            return (
              <Pressable
                key={opt.key}
                testID={opt.testId}
                onPress={() => {
                  if (!active) {
                    void triggerTabSwitchHaptic();
                    setChartMode(opt.key);
                  }
                }}
                hitSlop={{ top: 6, bottom: 6 }}
                accessibilityRole="tab"
                accessibilityLabel={`Chế độ hiển thị ${opt.label}`}
                accessibilityState={{ selected: active }}
                style={[styles.miniPillBtn, { borderRadius: radius.sm, backgroundColor: active ? colors.surface.surface : "transparent", borderColor: active ? colors.border.strong : "transparent" }]}
              >
                <Text maxFontSizeMultiplier={maxCellScale} style={[typography.scale.caption, { color: active ? colors.brand.accentInk : colors.ink.muted, fontWeight: active ? "700" : "600" }]}>
                  {opt.label}
                </Text>
              </Pressable>
            );
          })}
        </View>

        {chartMode === "treemap" ? (
          <View
            accessibilityRole="tablist"
            style={[styles.miniPillGroup, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md }]}
          >
            {(
              [
                { key: "issuers", label: "Số DN", testId: "sector-heatmap-size-issuers" },
                { key: "debt", label: "Tổng nợ", testId: "sector-heatmap-size-debt" },
              ] as const
            ).map((opt) => {
              const active = sizeBy === opt.key;
              return (
                <Pressable
                  key={opt.key}
                  testID={opt.testId}
                  onPress={() => {
                    if (!active) {
                      void triggerFilterToggleHaptic();
                      setSizeBy(opt.key);
                    }
                  }}
                  hitSlop={{ top: 6, bottom: 6 }}
                  accessibilityRole="tab"
                  accessibilityLabel={`Diện tích ô theo ${opt.label}`}
                  accessibilityState={{ selected: active }}
                  style={[styles.miniPillBtn, { borderRadius: radius.sm, backgroundColor: active ? colors.surface.surface : "transparent", borderColor: active ? colors.border.strong : "transparent" }]}
                >
                  <Text maxFontSizeMultiplier={maxCellScale} style={[typography.scale.caption, { color: active ? colors.brand.accentInk : colors.ink.muted, fontWeight: active ? "700" : "600" }]}>
                    {opt.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        ) : (
          <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary }]}>
            {`${formatIntegerVi(sortedSectors.length)} ngành`}
          </Text>
        )}
      </View>

      <SegmentedTabs
        testID="sector-heatmap-metric-tabs"
        options={METRIC_OPTIONS}
        value={metric}
        onChange={setUserSelectedMetric}
      />

      {chartMode === "treemap" ? (
        <View onLayout={handleLayout} style={[styles.canvasBox, { height: treemapHeight }]}>
          <Svg
            testID="sector-heatmap-svg"
            width={canvasWidth}
            height={treemapHeight}
            viewBox={`0 0 ${canvasWidth} ${treemapHeight}`}
            pointerEvents="none"
          >
            {tiles.map((tile) => {
              const isInspected = tile.sector.icb_code_level2 === activeInspectedCode;
              return (
                <Rect
                  key={tile.sector.icb_code_level2}
                  testID={`sector-heatmap-rect-${tile.sector.icb_code_level2}`}
                  x={tile.x}
                  y={tile.y}
                  width={tile.w}
                  height={tile.h}
                  rx={radius.md}
                  ry={radius.md}
                  fill={tile.quintileColor}
                  fillOpacity={tile.isMissing ? 1 : isInspected ? 0.28 : 0.16}
                  stroke={tile.isMissing ? colors.border.strong : isInspected ? colors.ink.primary : tile.quintileColor}
                  strokeOpacity={tile.isMissing ? 1 : isInspected ? 0.9 : 0.5}
                  strokeWidth={isInspected ? 1.8 : 1}
                />
              );
            })}
          </Svg>

          {tiles.map((tile) => {
            const isLarge = tile.w >= 96 && tile.h >= 58;
            const isMedium = tile.w >= 62 && tile.h >= 40;
            return (
              <Pressable
                key={tile.sector.icb_code_level2}
                testID={`sector-heatmap-tile-${tile.sector.icb_code_level2}`}
                onPress={() => handleSectorPress(tile.sector.icb_code_level2)}
                accessibilityRole="button"
                accessibilityLabel={tile.accessibilityText}
                style={({ pressed }) => [
                  styles.tileOverlay,
                  {
                    left: tile.x,
                    top: tile.y,
                    width: tile.w,
                    height: tile.h,
                    borderRadius: radius.md,
                    paddingHorizontal: isLarge ? spacing[2] : spacing[1],
                    paddingVertical: isLarge ? spacing["1_5"] : spacing[1],
                    backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                    opacity: pressed ? 0.9 : 1,
                  },
                ]}
              >
                <Text
                  numberOfLines={isLarge ? 2 : 1}
                  maxFontSizeMultiplier={maxCellScale}
                  style={[isLarge ? typography.scale.label : typography.scale.caption, { color: colors.ink.primary, fontWeight: "600", flexShrink: 1 }]}
                >
                  {tile.sectorName}
                </Text>

                {isMedium ? (
                  <View
                    style={[
                      tile.w >= 145
                        ? styles.tileFooter
                        : { flexDirection: "column", alignItems: "flex-start" },
                      { gap: tile.w >= 145 ? spacing[1] : 1 },
                    ]}
                  >
                    <Text
                      numberOfLines={1}
                      maxFontSizeMultiplier={maxCellScale}
                      style={[TABULAR_NUMS_STYLE, isLarge ? typography.scale.sectionTitle : typography.scale.monoCell, { color: tile.isMissing ? colors.ink.muted : colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontWeight: "700" }]}
                    >
                      {tile.metricDisplay}
                    </Text>
                    {isLarge ? (
                      <Text
                        numberOfLines={1}
                        maxFontSizeMultiplier={maxCellScale}
                        style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary }]}
                      >
                        {tile.sizeSubLabel}
                      </Text>
                    ) : null}
                  </View>
                ) : (
                  <Text
                    numberOfLines={1}
                    maxFontSizeMultiplier={maxCellScale}
                    style={[
                      TABULAR_NUMS_STYLE,
                      {
                        color: tile.isMissing ? colors.ink.muted : colors.ink.primary,
                        fontFamily: typography.fontFamily.monoPrimary,
                        // optical: 10px compact treemap cell metric readout
                        fontSize: 10,
                        lineHeight: 12,
                        fontWeight: "700",
                      },
                    ]}
                  >
                    {tile.metricDisplay}
                  </Text>
                )}
              </Pressable>
            );
          })}
        </View>
      ) : (
        <View
          testID="sector-heatmap-ranked-list"
          style={[styles.rankedBox, { borderColor: colors.border.default, borderRadius: radius.md, backgroundColor: colors.surface.canvas }]}
        >
          {sortedSectors.map((sector, idx) => {
            const rawVal = getRawMetricValue(sector, metric);
            const quintile = quintileMap.get(sector.icb_code_level2) ?? null;
            const barColor = quintile ? colors.quintile[quintile] : colors.border.strong;
            const pctWidth = rawVal !== null && rawVal > 0 ? Math.max(4, Math.min(100, (rawVal / maxRankedMetric) * 100)) : 0;
            const sectorName = sanitizeTextVi(sector.icb_name_level2, sector.icb_code_level2);
            const metricDisplay = formatMetricDisplay(rawVal, metric);
            const isInspected = sector.icb_code_level2 === activeInspectedCode;

            return (
              <Pressable
                key={sector.icb_code_level2}
                testID={`sector-heatmap-rank-${sector.icb_code_level2}`}
                onPress={() => handleSectorPress(sector.icb_code_level2)}
                accessibilityRole="button"
                accessibilityLabel={`Xếp hạng ${idx + 1}: ngành ${sectorName}, ${metricNameVi} ${metricDisplay}, ${formatIntegerVi(sector.issuer_count)} doanh nghiệp`}
                style={({ pressed }) => [
                  styles.rankedRow,
                  {
                    paddingHorizontal: spacing["2_5"],
                    paddingVertical: spacing[2],
                    borderTopWidth: idx === 0 ? 0 : StyleSheet.hairlineWidth,
                    borderTopColor: colors.border.default,
                    backgroundColor: pressed ? colors.surface.surfaceHover : isInspected ? colors.brand.accentSoft : colors.surface.surface,
                  },
                ]}
              >
                <View style={styles.rankedTopLine}>
                  <Text numberOfLines={1} style={[typography.scale.label, { color: colors.ink.primary, fontWeight: isInspected ? "700" : "600", flex: 1 }]}>
                    {sectorName}
                  </Text>
                  <Text maxFontSizeMultiplier={maxCellScale} style={[TABULAR_NUMS_STYLE, typography.scale.monoCell, { color: rawVal === null ? colors.ink.subtle : colors.ink.primary, fontWeight: "700" }]}>
                    {metricDisplay}
                  </Text>
                </View>
                <View style={[styles.rankedBarRow, { gap: spacing[2] }]}>
                  <View style={[styles.rankedTrack, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.pill }]}>
                    {pctWidth > 0 ? (
                      <View style={[styles.rankedFill, { width: `${pctWidth}%`, backgroundColor: barColor, borderRadius: radius.pill }]} />
                    ) : null}
                  </View>
                  <Text maxFontSizeMultiplier={maxCellScale} style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary, minWidth: 44, textAlign: "right" }]}>
                    {`${formatIntegerVi(sector.issuer_count)} DN`}
                  </Text>
                </View>
              </Pressable>
            );
          })}
        </View>
      )}

      {inspectedSector ? (
        <View
          testID="sector-heatmap-inspect-bar"
          style={[styles.inspectBar, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.strong, borderRadius: radius.md, padding: spacing["2_5"], gap: spacing[2] }]}
        >
          <View style={[styles.inspectHeader, { gap: spacing[2] }]}>
            <View style={[styles.inspectTitleWrap, { gap: spacing["1_5"] }]}>
              <View style={[styles.inspectDot, { backgroundColor: inspectedDotColor, borderRadius: radius.pill }]} />
              <Text numberOfLines={1} style={[typography.scale.cardTitle, { color: colors.ink.primary, fontWeight: "700", flexShrink: 1 }]}>
                {sanitizeTextVi(inspectedSector.icb_name_level2, inspectedSector.icb_code_level2)}
              </Text>
            </View>
            <Button
              testID="sector-heatmap-inspect-filter-btn"
              title="Sàng lọc ngành →"
              variant="primary"
              size="sm"
              onPress={() => onSelectSector(inspectedSector.icb_code_level2)}
            />
          </View>

          <View style={[styles.inspectStatsRow, { borderTopColor: colors.border.default, paddingTop: spacing[2] }]}>
            {inspectStats.map((stat, idx) => (
              <View
                key={stat.label}
                style={[styles.inspectStatCol, idx > 0 && [styles.inspectStatDivider, { borderLeftColor: colors.border.default }]]}
              >
                <Text numberOfLines={1} style={[typography.scale.caption, { color: colors.ink.subtle }]}>
                  {stat.label}
                </Text>
                <Text numberOfLines={1} maxFontSizeMultiplier={maxCellScale} style={[TABULAR_NUMS_STYLE, typography.scale.monoCell, { color: stat.color, fontWeight: "700" }]}>
                  {stat.value}
                </Text>
              </View>
            ))}
          </View>
        </View>
      ) : null}

      <View style={[styles.legendRow, { gap: spacing[2] }]}>
        {LEGEND_ITEMS.map((item) => (
          <View key={item.key} style={[styles.legendItem, { gap: 4 }]}>
            <View style={[styles.legendSwatch, { backgroundColor: colors.quintile[item.key], borderRadius: radius.sm }]} />
            <Text style={[typography.scale.caption, { color: colors.ink.muted }]}>{item.label}</Text>
          </View>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  toolbarRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  miniPillGroup: { flexDirection: "row", alignItems: "center", borderWidth: 1, borderCurve: "continuous", padding: 2, gap: 2 },
  miniPillBtn: { minHeight: 30, paddingHorizontal: 10, borderWidth: 1, borderCurve: "continuous", alignItems: "center", justifyContent: "center" },
  canvasBox: { width: "100%", position: "relative" },
  tileOverlay: { position: "absolute", justifyContent: "space-between", overflow: "hidden", borderCurve: "continuous" },
  tileFooter: { flexDirection: "row", alignItems: "baseline", justifyContent: "space-between" },
  rankedBox: { borderWidth: 1, borderCurve: "continuous", overflow: "hidden" },
  rankedRow: { minHeight: 48, gap: 6, justifyContent: "center" },
  rankedTopLine: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  rankedBarRow: { flexDirection: "row", alignItems: "center" },
  rankedTrack: { flex: 1, height: 6, overflow: "hidden" },
  rankedFill: { height: "100%" },
  inspectBar: { borderWidth: 1, borderCurve: "continuous" },
  inspectHeader: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  inspectTitleWrap: { flexDirection: "row", alignItems: "center", flex: 1, minWidth: 0 },
  inspectDot: { width: 8, height: 8, flexShrink: 0 },
  inspectStatsRow: { flexDirection: "row", alignItems: "stretch", borderTopWidth: StyleSheet.hairlineWidth },
  inspectStatCol: { flex: 1, minWidth: 0, gap: 2, paddingHorizontal: 4 },
  inspectStatDivider: { borderLeftWidth: StyleSheet.hairlineWidth },
  legendRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  legendItem: { flexDirection: "row", alignItems: "center" },
  legendSwatch: { width: 10, height: 10 },
});
