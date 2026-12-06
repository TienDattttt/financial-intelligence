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
import { TABULAR_NUMS_STYLE, formatIntegerVi, formatNumberVi, formatPercentVi } from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";

export type SectorHeatmapMetric = "distress_prob" | "distress_zone_pct" | "avg_red_flags";
export type QuintileKey = "q1" | "q2" | "q3" | "q4" | "q5";

const METRIC_OPTIONS: readonly TabOption<SectorHeatmapMetric>[] = [
  {
    key: "distress_prob",
    label: "XS kiệt quệ",
    testID: "sector-heatmap-metric-distress_prob",
    accessibilityLabel: "Xác suất kiệt quệ trung vị",
  },
  {
    key: "distress_zone_pct",
    label: "% Nguy cơ",
    testID: "sector-heatmap-metric-distress_zone_pct",
    accessibilityLabel: "Tỷ lệ doanh nghiệp vùng nguy cơ",
  },
  {
    key: "avg_red_flags",
    label: "Cờ đỏ TB",
    testID: "sector-heatmap-metric-avg_red_flags",
    accessibilityLabel: "Số cờ đỏ trung bình mỗi doanh nghiệp",
  },
];

const QUINTILE_LABELS_VI: Record<QuintileKey, string> = {
  q1: "Rủi ro rất cao",
  q2: "Rủi ro cao",
  q3: "Trung bình",
  q4: "Rủi ro thấp",
  q5: "An toàn nhất",
};

const DEFAULT_VISIBLE_SECTORS = 8;
const TILE_GAP = 8;
const TILE_HEIGHT = 84;
const TILE_ACCENT_WIDTH = 4;

export interface SectorHeatmapSvgProps {
  readonly sectors: readonly SectorRiskItem[];
  readonly onSelectSector: (icbCodeLevel2: string) => void;
  readonly testID?: string;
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
    if (value >= 0.2) return "q1";
    if (value >= 0.12) return "q2";
    if (value >= 0.06) return "q3";
    if (value >= 0.025) return "q4";
    return "q5";
  }
  if (metric === "distress_zone_pct") {
    if (value >= 0.3) return "q1";
    if (value >= 0.18) return "q2";
    if (value >= 0.08) return "q3";
    if (value > 0) return "q4";
    return "q5";
  }
  if (value >= 1.5) return "q1";
  if (value >= 1.0) return "q2";
  if (value >= 0.6) return "q3";
  if (value >= 0.25) return "q4";
  return "q5";
}

function assignQuintiles(
  sectors: readonly SectorRiskItem[],
  metric: SectorHeatmapMetric,
): Map<string, QuintileKey | null> {
  const result = new Map<string, QuintileKey | null>();
  const validEntries = sectors
    .map((sector) => ({
      code: sector.icb_code_level2,
      val: getRawMetricValue(sector, metric),
    }))
    .filter((entry): entry is { code: string; val: number } => entry.val !== null)
    .sort((a, b) => a.val - b.val);

  for (const sector of sectors) {
    if (!validEntries.some((entry) => entry.code === sector.icb_code_level2)) {
      result.set(sector.icb_code_level2, null);
    }
  }

  if (validEntries.length === 0) {
    return result;
  }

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
    let q: QuintileKey;
    if (ratio >= 0.8) q = "q1";
    else if (ratio >= 0.6) q = "q2";
    else if (ratio >= 0.4) q = "q3";
    else if (ratio >= 0.2) q = "q4";
    else q = "q5";
    result.set(entry.code, q);
  });

  return result;
}

function formatMetricDisplay(value: number | null, metric: SectorHeatmapMetric): string {
  if (value === null) return "—";
  if (metric === "avg_red_flags") {
    return formatNumberVi(value, 2);
  }
  return formatPercentVi(value, { decimals: 1 });
}

export function SectorHeatmapSvg({
  sectors,
  onSelectSector,
  testID,
}: SectorHeatmapSvgProps): React.ReactElement {
  const { width: windowWidth } = useWindowDimensions();
  const { colors, radius, spacing, typography } = useTheme();
  const hasAnyDistressProb = useMemo(
    () =>
      sectors.some(
        (s) =>
          typeof s.median_distress_prob === "number" &&
          Number.isFinite(s.median_distress_prob),
      ),
    [sectors],
  );
  const [userSelectedMetric, setUserSelectedMetric] =
    useState<SectorHeatmapMetric | null>(null);
  const metric: SectorHeatmapMetric =
    userSelectedMetric ??
    (hasAnyDistressProb ? "distress_prob" : "distress_zone_pct");
  const [showAll, setShowAll] = useState(false);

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

  const activeSectors = useMemo(
    () => sectors.filter((s) => s.issuer_count > 0),
    [sectors],
  );

  const sortedSectors = useMemo(() => {
    return [...activeSectors].sort((a, b) => {
      const aVal = getRawMetricValue(a, metric);
      const bVal = getRawMetricValue(b, metric);
      if (aVal === null && bVal === null) return b.issuer_count - a.issuer_count;
      if (aVal === null) return 1;
      if (bVal === null) return -1;
      if (bVal !== aVal) return bVal - aVal;
      return b.issuer_count - a.issuer_count;
    });
  }, [activeSectors, metric]);

  const visibleSectors = useMemo(
    () => (showAll ? sortedSectors : sortedSectors.slice(0, DEFAULT_VISIBLE_SECTORS)),
    [showAll, sortedSectors],
  );

  const quintileMap = useMemo(
    () => assignQuintiles(activeSectors, metric),
    [activeSectors, metric],
  );

  const metricNameVi =
    metric === "distress_prob"
      ? "Xác suất kiệt quệ trung vị"
      : metric === "distress_zone_pct"
        ? "Tỷ lệ vùng nguy cơ"
        : "Số cờ đỏ trung bình";

  const { tiles, totalHeight } = useMemo(() => {
    const computed: ComputedTile[] = [];
    let currentY = 0;

    for (let i = 0; i < visibleSectors.length; i += 2) {
      const leftSector = visibleSectors[i];
      const rightSector = visibleSectors[i + 1];

      const rowPair = rightSector ? [leftSector, rightSector] : [leftSector];
      let rowWidths: number[];

      if (rowPair.length === 1) {
        rowWidths = [canvasWidth];
      } else {
        const available = Math.max(220, canvasWidth - TILE_GAP);
        const sumIssuers = leftSector.issuer_count + rightSector.issuer_count;
        const rawShare = sumIssuers > 0 ? leftSector.issuer_count / sumIssuers : 0.5;
        const clampedShare = Math.min(0.58, Math.max(0.42, rawShare));
        const leftW = Math.floor(available * clampedShare);
        const rightW = available - leftW;
        rowWidths = [leftW, rightW];
      }

      rowPair.forEach((sector, colIdx) => {
        const w = rowWidths[colIdx];
        const x = colIdx === 0 ? 0 : rowWidths[0] + TILE_GAP;
        const rawVal = getRawMetricValue(sector, metric);
        const isMissing = rawVal === null;
        const quintile = quintileMap.get(sector.icb_code_level2) ?? null;
        const quintileColor = quintile
          ? colors.quintile[quintile]
          : colors.surface.surfaceMuted;
        const metricDisplay = formatMetricDisplay(rawVal, metric);
        const sectorName = sanitizeTextVi(sector.icb_name_level2, sector.icb_code_level2);
        const quintileDesc = quintile ? QUINTILE_LABELS_VI[quintile] : "Chưa có dữ liệu";

        computed.push({
          sector,
          sectorName,
          x,
          y: currentY,
          w,
          h: TILE_HEIGHT,
          isMissing,
          quintile,
          quintileColor,
          metricDisplay,
          accessibilityText: `Ngành ${sectorName}, ${formatIntegerVi(sector.issuer_count)} doanh nghiệp, ${metricNameVi} ${metricDisplay}, ${quintileDesc}. Chạm để sàng lọc theo ngành.`,
        });
      });

      currentY += TILE_HEIGHT + TILE_GAP;
    }

    return {
      tiles: computed,
      totalHeight: Math.max(TILE_HEIGHT, currentY - TILE_GAP),
    };
  }, [canvasWidth, colors.quintile, colors.surface.surfaceMuted, metric, metricNameVi, quintileMap, visibleSectors]);

  const maxCellScale = typography.numericRules.dynamicType.tableCellMaxScale;
  const legendItems: readonly { readonly key: QuintileKey; readonly label: string }[] = [
    { key: "q5", label: "Thấp" },
    { key: "q4", label: "Ổn định" },
    { key: "q3", label: "Trung bình" },
    { key: "q2", label: "Cao" },
    { key: "q1", label: "Rất cao" },
  ];

  return (
    <View testID={testID ?? "sector-heatmap-container"} style={{ gap: spacing["2_5"] }}>
      <SegmentedTabs
        testID="sector-heatmap-metric-tabs"
        options={METRIC_OPTIONS}
        value={metric}
        onChange={setUserSelectedMetric}
      />

      <View
        onLayout={handleLayout}
        style={[styles.canvasBox, { height: totalHeight }]}
      >
        <Svg
          testID="sector-heatmap-svg"
          width={canvasWidth}
          height={totalHeight}
          viewBox={`0 0 ${canvasWidth} ${totalHeight}`}
          pointerEvents="none"
        >
          {tiles.map((tile) => (
            <React.Fragment key={tile.sector.icb_code_level2}>
              <Rect
                testID={`sector-heatmap-rect-${tile.sector.icb_code_level2}`}
                x={tile.x}
                y={tile.y}
                width={tile.w}
                height={tile.h}
                rx={radius.md}
                ry={radius.md}
                fill={tile.quintileColor}
                fillOpacity={tile.isMissing ? 1 : 0.16}
                stroke={tile.isMissing ? colors.border.strong : tile.quintileColor}
                strokeOpacity={tile.isMissing ? 1 : 0.45}
                strokeWidth={1}
              />
              {!tile.isMissing ? (
                <Rect
                  x={tile.x}
                  y={tile.y}
                  width={TILE_ACCENT_WIDTH}
                  height={tile.h}
                  rx={2}
                  ry={2}
                  fill={tile.quintileColor}
                />
              ) : null}
            </React.Fragment>
          ))}
        </Svg>

        {tiles.map((tile) => (
          <Pressable
            key={tile.sector.icb_code_level2}
            testID={`sector-heatmap-tile-${tile.sector.icb_code_level2}`}
            onPress={() => {
              void triggerFilterToggleHaptic();
              onSelectSector(tile.sector.icb_code_level2);
            }}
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
                paddingLeft: spacing[3],
                paddingRight: spacing[2],
                paddingVertical: spacing[2],
                backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                opacity: pressed ? 0.9 : 1,
              },
            ]}
          >
            <Text
              numberOfLines={2}
              maxFontSizeMultiplier={maxCellScale}
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                lineHeight: typography.scale.label.lineHeight,
                fontWeight: "600",
                flexShrink: 1,
              }}
            >
              {tile.sectorName}
            </Text>

            <View style={[styles.tileFooter, { gap: spacing[1] }]}>
              <Text
                numberOfLines={1}
                maxFontSizeMultiplier={maxCellScale}
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: tile.isMissing ? colors.ink.muted : colors.ink.primary,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.sectionTitle.fontSize,
                    lineHeight: typography.scale.sectionTitle.lineHeight,
                    fontWeight: "700",
                  },
                ]}
              >
                {tile.metricDisplay}
              </Text>
              <Text
                numberOfLines={1}
                maxFontSizeMultiplier={maxCellScale}
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    lineHeight: typography.scale.caption.lineHeight,
                    fontWeight: "500",
                  },
                ]}
              >
                {`${formatIntegerVi(tile.sector.issuer_count)} DN`}
              </Text>
            </View>
          </Pressable>
        ))}
      </View>

      <View style={[styles.legendRow, { gap: spacing[2] }]}>
        {legendItems.map((item) => (
          <View key={item.key} style={[styles.legendItem, { gap: 4 }]}>
            <View
              style={[
                styles.legendSwatch,
                {
                  backgroundColor: colors.quintile[item.key],
                  borderRadius: radius.sm,
                },
              ]}
            />
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                lineHeight: typography.scale.caption.lineHeight,
              }}
            >
              {item.label}
            </Text>
          </View>
        ))}
      </View>

      {sortedSectors.length > DEFAULT_VISIBLE_SECTORS ? (
        <Button
          testID="sector-heatmap-toggle-all"
          variant="ghost"
          size="sm"
          title={
            showAll
              ? "Thu gọn danh sách ngành"
              : `Xem tất cả ${formatIntegerVi(sortedSectors.length)} ngành`
          }
          onPress={() => setShowAll((prev) => !prev)}
        />
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  canvasBox: {
    width: "100%",
    position: "relative",
  },
  tileOverlay: {
    position: "absolute",
    minHeight: 44,
    justifyContent: "space-between",
    borderCurve: "continuous",
  },
  tileFooter: {
    flexDirection: "row",
    alignItems: "baseline",
    justifyContent: "space-between",
  },
  legendRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
  },
  legendItem: {
    flexDirection: "row",
    alignItems: "center",
  },
  legendSwatch: {
    width: 10,
    height: 10,
  },
});
