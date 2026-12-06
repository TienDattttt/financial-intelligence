import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { G, Line, Rect, Text as SvgText } from "react-native-svg";

import type { StressSectorSummaryItem } from "@/api/queries/pro-analytics";
import { sanitizeTextVi } from "@/compliance/legal";
import { useTheme } from "@/theme/theme-context";
import {
  MINUS_SIGN,
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatNumberVi,
  formatPercentVi,
} from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";

export interface StressImpactSvgProps {
  readonly sectors: readonly StressSectorSummaryItem[];
  readonly pinnedSectorMap?: ReadonlyMap<string, StressSectorSummaryItem>;
  readonly selectedSectorCode?: string | null;
  readonly onSelectSector?: (icbCode: string | null) => void;
  readonly maxSectors?: number;
  readonly emptyLabel?: string;
  readonly testID?: string;
}

const FALLBACK_WIDTH = 320;
const ROW_HEIGHT = 48;
const TOP_PAD = 8;
const BOTTOM_PAD = 18;
const LEFT_PAD = 6;
const RIGHT_PAD = 6;

function clampRatio01(value: number | null | undefined): number {
  if (typeof value !== "number" || !Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(1, value));
}

function truncateLabel(raw: string, maxChars = 22): string {
  if (raw.length <= maxChars) return raw;
  return `${raw.slice(0, maxChars - 1)}…`;
}

function formatCompactPpDelta(decimalDelta: number): string {
  const pp = decimalDelta * 100;
  if (Math.abs(pp) < 0.05) return "0,0 đ%";
  const abs = formatNumberVi(Math.abs(pp), 1);
  return pp < 0 ? `${MINUS_SIGN}${abs} đ%` : `+${abs} đ%`;
}

function formatCompactBillionsDelta(deltaVnd: number): string {
  if (!Number.isFinite(deltaVnd)) return "—";
  const b = deltaVnd / 1_000_000_000;
  if (Math.abs(b) < 0.05) return "0 tỷ";
  const abs = formatNumberVi(Math.abs(b), Math.abs(b) >= 100 ? 0 : 1);
  return b < 0 ? `${MINUS_SIGN}${abs} tỷ` : `+${abs} tỷ`;
}

export function StressImpactSvg({
  sectors,
  pinnedSectorMap,
  selectedSectorCode = null,
  onSelectSector,
  maxSectors = 8,
  emptyLabel = "Chưa có dữ liệu phân bổ dư nợ rủi ro theo ngành.",
  testID = "s20-stress-impact",
}: StressImpactSvgProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [canvasWidth, setCanvasWidth] = useState<number>(FALLBACK_WIDTH);
  const [showAllSectors, setShowAllSectors] = useState<boolean>(false);

  const isCompareMode = Boolean(pinnedSectorMap && pinnedSectorMap.size > 0);
  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 100 && Math.abs(nextW - canvasWidth) >= 2) setCanvasWidth(nextW);
  };

  const allSortedSectors = useMemo(() => {
    const valid = sectors.filter(
      (item) =>
        typeof item.stressed_debt_at_risk_pct === "number" &&
        Number.isFinite(item.stressed_debt_at_risk_pct) &&
        typeof item.baseline_debt_at_risk_pct === "number" &&
        Number.isFinite(item.baseline_debt_at_risk_pct),
    );
    return [...valid].sort((a, b) => {
      if (isCompareMode && pinnedSectorMap) {
        const aPin = pinnedSectorMap.get(a.icb_code_level2)?.stressed_debt_at_risk_pct ?? 0;
        const bPin = pinnedSectorMap.get(b.icb_code_level2)?.stressed_debt_at_risk_pct ?? 0;
        const diffAbs = Math.abs(b.stressed_debt_at_risk_pct - bPin) - Math.abs(a.stressed_debt_at_risk_pct - aPin);
        if (Math.abs(diffAbs) > 1e-6) return diffAbs;
      }
      const deltaB = b.stressed_debt_at_risk_pct - b.baseline_debt_at_risk_pct;
      const deltaA = a.stressed_debt_at_risk_pct - a.baseline_debt_at_risk_pct;
      if (Math.abs(deltaB - deltaA) > 1e-6) return deltaB - deltaA;
      return b.stressed_debt_at_risk_pct - a.stressed_debt_at_risk_pct;
    });
  }, [isCompareMode, pinnedSectorMap, sectors]);

  const displayedSectors = useMemo(
    () => (showAllSectors ? allSortedSectors : allSortedSectors.slice(0, Math.max(1, maxSectors))),
    [allSortedSectors, maxSectors, showAllSectors],
  );

  const safeWidth = Number.isFinite(canvasWidth) && canvasWidth > 120 ? canvasWidth : FALLBACK_WIDTH;
  const chartHeight = TOP_PAD + displayedSectors.length * ROW_HEIGHT + BOTTOM_PAD;
  const barTrackWidth = Math.max(60, safeWidth - LEFT_PAD - RIGHT_PAD);

  const maxObservedPct = useMemo(() => {
    let peak = 0.25;
    for (const item of displayedSectors) {
      peak = Math.max(peak, clampRatio01(item.baseline_debt_at_risk_pct), clampRatio01(item.stressed_debt_at_risk_pct));
      const pinned = pinnedSectorMap?.get(item.icb_code_level2);
      if (pinned) peak = Math.max(peak, clampRatio01(pinned.stressed_debt_at_risk_pct));
    }
    return Math.min(1, Math.max(0.25, peak * 1.12));
  }, [displayedSectors, pinnedSectorMap]);

  const accessibilityLabel = useMemo(() => {
    if (displayedSectors.length === 0) return `Biểu đồ tác động stress-test theo ngành: ${emptyLabel}`;
    const summary = displayedSectors
      .map((s) => {
        const name = sanitizeTextVi(s.icb_name_level2, s.icb_code_level2);
        const base = formatPercentVi(s.baseline_debt_at_risk_pct, { decimals: 1 });
        const stressed = formatPercentVi(s.stressed_debt_at_risk_pct, { decimals: 1 });
        return `${name}: cơ sở ${base}, sau sốc ${stressed}`;
      })
      .join("; ");
    return `Biểu đồ tỷ trọng nợ rủi ro theo ngành (trước và sau cú sốc): ${summary}.`;
  }, [displayedSectors, emptyLabel]);

  if (displayedSectors.length === 0) {
    return (
      <View
        testID={`${testID}-empty`}
        accessible
        accessibilityRole="text"
        accessibilityLabel={accessibilityLabel}
        style={[
          styles.emptyBox,
          { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing[3] },
        ]}
      >
        <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, textAlign: "center" }}>
          {emptyLabel}
        </Text>
      </View>
    );
  }

  const captionSize = typography.scale.caption.fontSize;
  const hasMoreSectors = allSortedSectors.length > maxSectors;

  return (
    <View style={{ gap: spacing[2] }}>
      <View
        testID={`${testID}-chart`}
        accessible={!onSelectSector}
        accessibilityRole="image"
        accessibilityLabel={accessibilityLabel}
        onLayout={handleLayout}
        style={styles.chartWrap}
      >
        <Svg testID={`${testID}-svg`} width={safeWidth} height={chartHeight} viewBox={`0 0 ${safeWidth} ${chartHeight}`}>
          {[0.25, 0.5, 0.75, 1].map((tick) => {
            const safeX = Number((LEFT_PAD + tick * barTrackWidth).toFixed(2));
            return (
              <React.Fragment key={tick}>
                <Line
                  x1={safeX}
                  y1={TOP_PAD}
                  x2={safeX}
                  y2={chartHeight - BOTTOM_PAD}
                  stroke={colors.border.chartSplitLine}
                  strokeWidth={1}
                  strokeDasharray="3 3"
                />
                <SvgText x={safeX} y={chartHeight - 4} fill={colors.ink.subtle} fontSize={9.5} textAnchor="end">
                  {formatPercentVi(tick * maxObservedPct, { decimals: 0 })}
                </SvgText>
              </React.Fragment>
            );
          })}

          {displayedSectors.map((sector, idx) => {
            const rowTop = TOP_PAD + idx * ROW_HEIGHT;
            const code = sector.icb_code_level2;
            const isSelected = selectedSectorCode !== null && selectedSectorCode === code;
            const isDimmed = selectedSectorCode !== null && !isSelected;
            const sectorLabel = truncateLabel(sanitizeTextVi(sector.icb_name_level2, code), 22);

            const pinned = isCompareMode ? pinnedSectorMap?.get(code) : undefined;
            const topPct = isCompareMode ? clampRatio01(pinned?.stressed_debt_at_risk_pct ?? 0) : clampRatio01(sector.baseline_debt_at_risk_pct);
            const botPct = clampRatio01(sector.stressed_debt_at_risk_pct);
            const topW = Math.max(2, Number(((topPct / maxObservedPct) * barTrackWidth).toFixed(2)));
            const botW = Math.max(2, Number(((botPct / maxObservedPct) * barTrackWidth).toFixed(2)));

            const deltaPct = botPct - topPct;
            const isWorse = deltaPct > 1e-4;
            const botColor = isWorse ? colors.risk.high : colors.risk.low;

            const vndA = (pinned?.total_debt_sum ?? sector.total_debt_sum) * topPct;
            const vndB = sector.total_debt_sum * botPct;
            const rightReadout = isCompareMode
              ? `${formatCompactPpDelta(deltaPct)} · ${formatCompactBillionsDelta(vndB - vndA)}`
              : `${formatPercentVi(topPct, { decimals: 1 })} → ${formatPercentVi(botPct, { decimals: 1 })} (${formatIntegerVi(sector.newly_distressed_count)} mới)`;

            return (
              <G key={code || String(idx)} opacity={isDimmed ? 0.36 : 1}>
                {isSelected ? (
                  <>
                    <Rect x={0} y={rowTop} width={safeWidth} height={ROW_HEIGHT - 4} rx={6} fill={colors.brand.accentSoft} />
                    <Rect x={0} y={rowTop + 4} width={3} height={ROW_HEIGHT - 12} rx={1.5} fill={colors.brand.accentInk} />
                  </>
                ) : null}

                <SvgText x={LEFT_PAD} y={rowTop + 13} fill={isSelected ? colors.brand.accentInk : colors.ink.primary} fontSize={11} fontWeight="700" textAnchor="start">
                  {sectorLabel}
                </SvgText>
                <SvgText x={safeWidth - RIGHT_PAD} y={rowTop + 13} fill={isWorse ? colors.risk.high : colors.ink.muted} fontSize={10} fontWeight="600" textAnchor="end">
                  {rightReadout}
                </SvgText>

                <Rect x={LEFT_PAD} y={rowTop + 19} width={barTrackWidth} height={18} rx={4} fill={colors.surface.surfaceMuted} />
                <Rect x={LEFT_PAD} y={rowTop + 20} width={Math.min(barTrackWidth, topW)} height={6.5} rx={2.5} fill={colors.brand.accentInk} />
                <Rect x={LEFT_PAD} y={rowTop + 29} width={Math.min(barTrackWidth, botW)} height={6.5} rx={2.5} fill={botColor} />
              </G>
            );
          })}
        </Svg>

        {onSelectSector ? (
          <View style={[styles.hitLayer, { top: TOP_PAD }]}>
            {displayedSectors.map((sector) => {
              const code = sector.icb_code_level2;
              const name = sanitizeTextVi(sector.icb_name_level2, code);
              const isSelected = selectedSectorCode === code;
              return (
                <Pressable
                  key={code}
                  testID={`${testID}-row-${code}`}
                  onPress={() => {
                    void triggerFilterToggleHaptic();
                    onSelectSector(isSelected ? null : code);
                  }}
                  accessibilityRole="button"
                  accessibilityLabel={isSelected ? `Bỏ lọc ngành ${name}` : `Lọc doanh nghiệp theo ngành ${name}`}
                  accessibilityState={{ selected: isSelected }}
                  style={{ height: ROW_HEIGHT }}
                />
              );
            })}
          </View>
        ) : null}
      </View>

      <View style={[styles.footerRow, { gap: spacing[2] }]}>
        <View style={[styles.legendRow, { gap: spacing[3] }]}>
          <View style={[styles.legendItem, { gap: spacing[1] }]}>
            <View style={[styles.swatch, { backgroundColor: colors.brand.accentInk, borderRadius: radius.sm }]} />
            <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize }]}>
              {isCompareMode ? "Kịch bản A" : "Nợ rủi ro cơ sở"}
            </Text>
          </View>
          <View style={[styles.legendItem, { gap: spacing[1] }]}>
            <View style={[styles.swatch, { backgroundColor: colors.risk.high, borderRadius: radius.sm }]} />
            <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize }]}>
              {isCompareMode ? "Kịch bản B" : "Sau cú sốc"}
            </Text>
          </View>
        </View>

        {hasMoreSectors ? (
          <Pressable
            testID={`${testID}-toggle-all`}
            onPress={() => {
              void triggerFilterToggleHaptic();
              setShowAllSectors((prev) => !prev);
            }}
            accessibilityRole="button"
            accessibilityLabel={showAllSectors ? `Thu gọn top ${maxSectors} ngành` : `Xem tất cả ${allSortedSectors.length} ngành`}
            style={({ pressed }) => [
              styles.toggleBtn,
              {
                backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted,
                borderColor: colors.border.default,
                borderRadius: radius.pill,
                paddingHorizontal: spacing["2_5"],
                paddingVertical: 4,
              },
            ]}
          >
            <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700" }}>
              {showAllSectors ? `Thu gọn top ${maxSectors}` : `Xem tất cả ${allSortedSectors.length} ngành`}
            </Text>
          </Pressable>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  chartWrap: { width: "100%", overflow: "hidden", position: "relative" },
  hitLayer: { position: "absolute", left: 0, right: 0 },
  emptyBox: { borderWidth: 1, borderCurve: "continuous" },
  footerRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between" },
  legendRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  legendItem: { flexDirection: "row", alignItems: "center" },
  swatch: { width: 10, height: 10 },
  toggleBtn: { borderWidth: 1, minHeight: 28, justifyContent: "center", alignItems: "center" },
});
