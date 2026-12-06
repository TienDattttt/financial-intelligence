import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View, useWindowDimensions, type LayoutChangeEvent } from "react-native";
import Svg, { Circle, Defs, Line, LinearGradient, Path, Polygon, Polyline, Rect, Stop, Text as SvgText } from "react-native-svg";

import type { CompanyMarketOverlayResponse } from "@/api/queries/company";
import { ErrorRetry, SkeletonShimmer } from "@/components/system-state-block";
import { useTheme } from "@/theme/theme-context";
import type { components } from "@/types/api.generated";
import { TABULAR_NUMS_STYLE, formatDateVi, formatNumberVi, formatPercentVi, formatVndPerShareVi } from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";

type PricePoint = components["schemas"]["PriceOverlayPointItem"];
type ModelMarker = components["schemas"]["ModelRiskMarkerItem"];
type RegulatoryMarker = components["schemas"]["RegulatoryEventMarkerItem"];

export type PriceTimeframe = "6M" | "1Y" | "3Y" | "5Y" | "ALL";

const TIMEFRAME_OPTIONS: readonly PriceTimeframe[] = ["6M", "1Y", "3Y", "5Y", "ALL"];
const CHART_HEIGHT = 200;
const PAD_LEFT = 6;
const PAD_RIGHT = 52;
const PRICE_TOP = 14;
const PRICE_BOTTOM = 144;
const VOL_TOP = 152;
const VOL_BOTTOM = 192;
const MAX_DISPLAY_POINTS = 120;
const TOUCH_BUCKETS = 20;

export interface PriceRiskOverlaySvgProps {
  readonly ticker: string;
  readonly overlay?: CompanyMarketOverlayResponse | null;
  readonly exchange?: string | null;
  readonly isLoading?: boolean;
  readonly isError?: boolean;
  readonly errorMessage?: string;
  readonly onRetry?: () => void;
  readonly testID?: string;
}

const isFiniteNum = (v: number | null | undefined): v is number =>
  typeof v === "number" && Number.isFinite(v);

function formatCompactVolumeVi(vol: number | null | undefined): string {
  if (!isFiniteNum(vol) || vol < 0) return "—";
  if (vol >= 1_000_000_000) return `${formatNumberVi(vol / 1_000_000_000, 2)} tỷ`;
  if (vol >= 1_000_000) return `${formatNumberVi(vol / 1_000_000, 2)} tr`;
  if (vol >= 1_000) return `${formatNumberVi(vol / 1_000, 1)}N`;
  return formatNumberVi(vol, 0);
}

function formatAxisPrice(val: number): string {
  if (!Number.isFinite(val)) return "";
  if (Math.abs(val) >= 1_000_000) return `${formatNumberVi(val / 1_000_000, 1)}M`;
  if (Math.abs(val) >= 1_000) return `${formatNumberVi(val / 1_000, 1)}k`;
  return formatNumberVi(val, 0);
}

function formatEventShortVi(eventType: string): string {
  const key = eventType.trim().toUpperCase();
  if (key.includes("DELIST")) return "Hủy niêm yết";
  if (key.includes("SUSPEND")) return "Đình chỉ GD";
  if (key.includes("RESTRICT")) return "Hạn chế GD";
  if (key.includes("CONTROL")) return "Kiểm soát";
  if (key.includes("WARN")) return "Cảnh báo sàn";
  if (key.includes("AUDIT")) return "Kiểm toán";
  return "Sự kiện pháp lý";
}

function filterByTimeframe(ordered: readonly PricePoint[], tf: PriceTimeframe): PricePoint[] {
  if (tf === "ALL" || ordered.length <= 2) return [...ordered];
  const latest = ordered[ordered.length - 1]?.trade_date.slice(0, 10) ?? "";
  const parts = latest.split("-").map(Number);
  if (parts.length !== 3 || parts.some((n) => !Number.isFinite(n))) return [...ordered];
  const d = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
  if (tf === "6M") d.setUTCMonth(d.getUTCMonth() - 6);
  else d.setUTCFullYear(d.getUTCFullYear() - (tf === "1Y" ? 1 : tf === "3Y" ? 3 : 5));
  const cutoff = d.toISOString().slice(0, 10);
  const idx = ordered.findIndex((pt) => pt.trade_date >= cutoff);
  return idx <= 0 ? [...ordered] : ordered.slice(Math.min(idx, ordered.length - 2));
}

function downsamplePoints(points: readonly PricePoint[], priorityDates: ReadonlySet<string>): PricePoint[] {
  if (points.length <= MAX_DISPLAY_POINTS) return [...points];
  const keepIdx = new Set<number>([0, points.length - 1]);
  let minIdx = 0;
  let maxIdx = 0;
  for (let i = 0; i < points.length; i += 1) {
    if (points[i].close_adj < points[minIdx].close_adj) minIdx = i;
    if (points[i].close_adj > points[maxIdx].close_adj) maxIdx = i;
    if (priorityDates.has(points[i].trade_date)) keepIdx.add(i);
  }
  keepIdx.add(minIdx);
  keepIdx.add(maxIdx);
  const step = (points.length - 1) / (MAX_DISPLAY_POINTS - 1);
  for (let k = 0; k < MAX_DISPLAY_POINTS; k += 1) {
    keepIdx.add(Math.min(points.length - 1, Math.round(k * step)));
  }
  return Array.from(keepIdx).sort((a, b) => a - b).map((i) => points[i]);
}

export function PriceRiskOverlaySvg({
  ticker,
  overlay,
  exchange,
  isLoading = false,
  isError = false,
  errorMessage,
  onRetry,
  testID = "s08-price-risk-overlay",
}: PriceRiskOverlaySvgProps): React.ReactElement {
  const { width: windowWidth } = useWindowDimensions();
  const { colors, radius, spacing, typography } = useTheme();
  const hasAnyMarkers =
    (overlay?.model_markers?.length ?? 0) + (overlay?.regulatory_markers?.length ?? 0) > 0;
  const [timeframe, setTimeframe] = useState<PriceTimeframe>(hasAnyMarkers ? "3Y" : "1Y");
  const [inspectedDate, setInspectedDate] = useState<string | null>(null);
  const [measuredWidth, setMeasuredWidth] = useState<number>(Math.max(240, Math.floor(windowWidth - 48)));

  const sansCaption = { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize };
  const monoCaption = [TABULAR_NUMS_STYLE, { fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }];

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 0 && Math.abs(nextW - measuredWidth) >= 2) setMeasuredWidth(nextW);
  };

  const orderedPoints = useMemo<PricePoint[]>(() => {
    const byDate = new Map<string, PricePoint>();
    for (const pt of overlay?.price_series ?? []) {
      const dt = pt.trade_date?.slice(0, 10);
      if (dt && isFiniteNum(pt.close_adj)) byDate.set(dt, { ...pt, trade_date: dt });
    }
    return Array.from(byDate.values()).sort((a, b) => a.trade_date.localeCompare(b.trade_date));
  }, [overlay?.price_series]);

  const { modelByDate, regByDate, priorityDates } = useMemo(() => {
    const mMap = new Map<string, ModelMarker[]>();
    const rMap = new Map<string, RegulatoryMarker[]>();
    const pSet = new Set<string>();
    for (const mm of overlay?.model_markers ?? []) {
      const dt = mm.aligned_trade_date?.slice(0, 10);
      if (!dt) continue;
      pSet.add(dt);
      mMap.set(dt, [...(mMap.get(dt) ?? []), mm]);
    }
    for (const rm of overlay?.regulatory_markers ?? []) {
      const dt = rm.aligned_trade_date?.slice(0, 10);
      if (!dt) continue;
      pSet.add(dt);
      rMap.set(dt, [...(rMap.get(dt) ?? []), rm]);
    }
    return { modelByDate: mMap, regByDate: rMap, priorityDates: pSet };
  }, [overlay?.model_markers, overlay?.regulatory_markers]);

  const visiblePoints = useMemo(
    () => downsamplePoints(filterByTimeframe(orderedPoints, timeframe), priorityDates),
    [orderedPoints, priorityDates, timeframe],
  );

  const activeIdx = useMemo(() => {
    if (visiblePoints.length === 0) return -1;
    if (inspectedDate) {
      const found = visiblePoints.findIndex((p) => p.trade_date === inspectedDate);
      if (found >= 0) return found;
    }
    return visiblePoints.length - 1;
  }, [inspectedDate, visiblePoints]);

  const activePoint = activeIdx >= 0 ? visiblePoints[activeIdx] : null;
  const firstPoint = visiblePoints[0] ?? null;
  const periodReturn = useMemo(() => {
    if (!firstPoint || !activePoint || Math.abs(firstPoint.close_adj) < 1e-6) return null;
    return (activePoint.close_adj - firstPoint.close_adj) / Math.abs(firstPoint.close_adj);
  }, [activePoint, firstPoint]);

  const lineColor =
    periodReturn === null || Math.abs(periodReturn) < 0.0005
      ? colors.brand.accentInk
      : periodReturn > 0
        ? colors.market.up
        : colors.market.down;

  const chartWidth = Math.max(200, Number.isFinite(measuredWidth) ? measuredWidth : 300);
  const plotW = Math.max(80, chartWidth - PAD_LEFT - PAD_RIGHT);
  const priceH = PRICE_BOTTOM - PRICE_TOP;
  const volH = VOL_BOTTOM - VOL_TOP;

  const geometry = useMemo(() => {
    if (visiblePoints.length === 0) return null;
    const baseWarn = overlay?.earliest_warning_summary?.base_close_adj;
    const prices = visiblePoints.map((p) => p.close_adj);
    let minP = Math.min(...prices);
    let maxP = Math.max(...prices);
    if (isFiniteNum(baseWarn)) {
      minP = Math.min(minP, baseWarn);
      maxP = Math.max(maxP, baseWarn);
    }
    const padSpan = maxP - minP > 0 ? (maxP - minP) * 0.08 : Math.max(Math.abs(maxP) * 0.05, 100);
    const domainMin = Math.max(0, minP - padSpan);
    const domainMax = maxP + padSpan;
    const domainSpan = Math.max(1e-6, domainMax - domainMin);
    const maxVol = visiblePoints.reduce((acc, p) => (isFiniteNum(p.volume) && p.volume > acc ? p.volume : acc), 0);
    const denomX = Math.max(1, visiblePoints.length - 1);
    const toX = (i: number) =>
      visiblePoints.length === 1
        ? Number((PAD_LEFT + plotW / 2).toFixed(2))
        : Number((PAD_LEFT + (i / denomX) * plotW).toFixed(2));
    const toY = (p: number) => Number((PRICE_TOP + (1 - (p - domainMin) / domainSpan) * priceH).toFixed(2));

    const coords = visiblePoints.map((pt, i) => ({
      x: toX(i),
      y: toY(pt.close_adj),
      isUp: i === 0 || pt.close_adj >= visiblePoints[i - 1].close_adj,
      vol: isFiniteNum(pt.volume) && pt.volume > 0 ? pt.volume : 0,
      pt,
    }));
    const polyline = coords.map((c) => `${c.x},${c.y}`).join(" ");
    const areaPath =
      coords.length >= 2
        ? `M ${coords[0].x} ${PRICE_BOTTOM} ${coords.map((c) => `L ${c.x} ${c.y}`).join(" ")} L ${coords[coords.length - 1].x} ${PRICE_BOTTOM} Z`
        : null;
    const warningLineY = isFiniteNum(baseWarn) ? toY(baseWarn) : null;
    const gridLevels = [domainMax, domainMin + domainSpan * 0.5, domainMin].map((val) => ({ val, y: toY(val) }));
    return { coords, polyline, areaPath, maxVol, warningLineY, gridLevels };
  }, [overlay?.earliest_warning_summary?.base_close_adj, plotW, priceH, visiblePoints]);

  const warningChips = useMemo(() => {
    const s = overlay?.earliest_warning_summary;
    if (!s) return [];
    return [
      { key: "t90", label: "T+90 ngày", pct: s.horizons?.["T+90d"]?.return_pct ?? null },
      { key: "t365", label: "T+365 ngày", pct: s.horizons?.["T+365d"]?.return_pct ?? null },
      { key: "reg", label: "→ Pháp lý", pct: s.to_first_regulatory_event?.return_pct ?? null },
      { key: "cur", label: "→ Hiện tại", pct: s.to_current?.return_pct ?? null },
    ];
  }, [overlay?.earliest_warning_summary]);

  if (isLoading && !overlay) return <SkeletonShimmer height={260} testID={`${testID}-skeleton`} />;
  if (isError && !overlay) {
    return (
      <ErrorRetry
        testID={`${testID}-error`}
        title="Không thể tải biểu đồ giá & cảnh báo"
        message={errorMessage ?? "Vui lòng thử lại."}
        onRetry={onRetry}
      />
    );
  }
  if (visiblePoints.length === 0 || !geometry || !activePoint) {
    return (
      <View
        testID={`${testID}-empty`}
        style={[
          styles.emptyNotice,
          { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing[3], gap: spacing[1] },
        ]}
      >
        <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }}>
          {`Phủ dữ liệu giá EOD · ${ticker}${exchange ? ` (${exchange})` : ""}`}
        </Text>
        <Text style={[sansCaption, { color: colors.ink.muted, lineHeight: typography.scale.caption.lineHeight }]}>
          Chưa ghi nhận chuỗi giá giao dịch lịch sử (EOD) cho mã này (thường gặp ở cổ phiếu UPCOM hoặc mới niêm yết). BCTC, bộ tỷ số chuẩn hóa và 10 cờ đỏ kế toán vẫn hiển thị đầy đủ.
        </Text>
      </View>
    );
  }

  const activeCoord = geometry.coords[activeIdx] ?? geometry.coords[geometry.coords.length - 1];
  const activeModels = modelByDate.get(activePoint.trade_date) ?? [];
  const activeRegs = regByDate.get(activePoint.trade_date) ?? [];
  const gradId = `priceAreaGrad-${ticker}`;
  const barW = Math.max(1.5, Math.min(5, (plotW / Math.max(1, visiblePoints.length)) * 0.68));
  const bucketCount = Math.min(TOUCH_BUCKETS, visiblePoints.length);

  const handleSelectBucket = (bucketIdx: number) => {
    const start = Math.floor((bucketIdx / bucketCount) * visiblePoints.length);
    const end = Math.max(start, Math.floor(((bucketIdx + 1) / bucketCount) * visiblePoints.length) - 1);
    let chosenIdx = Math.min(visiblePoints.length - 1, Math.round((start + end) / 2));
    for (let i = start; i <= end; i += 1) {
      if (priorityDates.has(visiblePoints[i].trade_date)) {
        chosenIdx = i;
        break;
      }
    }
    void triggerFilterToggleHaptic();
    const targetDate = visiblePoints[chosenIdx]?.trade_date ?? null;
    setInspectedDate(targetDate === visiblePoints[visiblePoints.length - 1]?.trade_date ? null : targetDate);
  };

  return (
    <View
      testID={testID}
      style={[
        styles.container,
        { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing.semantic.cardPadding, gap: spacing[2] },
      ]}
    >
      <View testID={`${testID}-hud`} style={{ gap: spacing[1] }}>
        <View style={[styles.hudTopRow, { gap: spacing[2] }]}>
          <View style={[styles.hudDateCluster, { gap: spacing["1_5"] }]}>
            <View style={[styles.liveDot, { backgroundColor: inspectedDate ? colors.brand.accentInk : lineColor, borderRadius: radius.pill }]} />
            <Text style={[...monoCaption, { color: colors.ink.muted, fontWeight: "600" }]}>
              {formatDateVi(activePoint.trade_date)}
            </Text>
            <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }]}>
              {`${formatVndPerShareVi(activePoint.close_adj)} VND`}
            </Text>
          </View>
          {periodReturn !== null ? (
            <View style={[styles.returnPill, { backgroundColor: periodReturn >= 0 ? colors.risk.lowSoft : colors.risk.highSoft, borderRadius: radius.sm }]}>
              <Text style={[...monoCaption, { color: periodReturn >= 0 ? colors.market.up : colors.market.down, fontWeight: "700" }]}>
                {`${formatPercentVi(periodReturn, { signed: true, decimals: 1 })} (${timeframe})`}
              </Text>
            </View>
          ) : null}
        </View>

        <View style={[styles.hudMetaRow, { gap: spacing[2] }]}>
          <Text style={[TABULAR_NUMS_STYLE, sansCaption, { color: colors.ink.subtle }]}>
            {`Drawdown đỉnh: ${formatPercentVi(activePoint.running_drawdown_pct, { alreadyPercent: true, signed: true, decimals: 1 })}${activePoint.volume > 0 ? ` · KL ${formatCompactVolumeVi(activePoint.volume)}` : ""}`}
          </Text>
          {inspectedDate ? (
            <Pressable
              testID={`${testID}-reset-btn`}
              onPress={() => setInspectedDate(null)}
              accessibilityRole="button"
              accessibilityLabel="Quay về phiên gần nhất"
              hitSlop={8}
            >
              <Text style={[sansCaption, { color: colors.brand.accentInk, fontWeight: "700" }]}>Mới nhất</Text>
            </Pressable>
          ) : null}
        </View>

        {activeModels.length > 0 || activeRegs.length > 0 ? (
          <View
            testID={`${testID}-marker-banner`}
            style={[styles.markerBanner, { backgroundColor: colors.risk.highSoft, borderColor: colors.risk.high, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: spacing[1], gap: 2 }]}
          >
            {activeModels.map((mm, idx) => (
              <Text key={`mm-${idx}`} style={[sansCaption, { color: colors.risk.high, fontWeight: "600" }]}>
                {`◆ Cảnh báo mô hình ${mm.risk_tier} (${formatDateVi(mm.disclosure_date)}) · 1Y PD ${formatPercentVi(mm.calibrated_distress_prob, { decimals: 1 })}`}
              </Text>
            ))}
            {activeRegs.map((rm, idx) => (
              <Text key={`rm-${idx}`} style={[sansCaption, { color: colors.risk.mid, fontWeight: "600" }]}>
                {`▲ ${formatEventShortVi(rm.event_type)} (${formatDateVi(rm.event_date)})`}
              </Text>
            ))}
          </View>
        ) : null}
      </View>

      <View
        testID={`${testID}-chart`}
        onLayout={handleLayout}
        accessible
        accessibilityRole="image"
        accessibilityLabel={`Biểu đồ giá điều chỉnh và cảnh báo sớm ${ticker}: phiên ${formatDateVi(activePoint.trade_date)}, giá ${formatVndPerShareVi(activePoint.close_adj)} VND.`}
        style={styles.canvasWrap}
      >
        <Svg testID={`${testID}-svg`} width={chartWidth} height={CHART_HEIGHT} viewBox={`0 0 ${chartWidth} ${CHART_HEIGHT}`}>
          <Defs>
            <LinearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
              <Stop offset="0%" stopColor={lineColor} stopOpacity={0.22} />
              <Stop offset="100%" stopColor={lineColor} stopOpacity={0.01} />
            </LinearGradient>
          </Defs>

          {geometry.gridLevels.map((lvl, idx) => (
            <React.Fragment key={idx}>
              <Line x1={PAD_LEFT} y1={lvl.y} x2={PAD_LEFT + plotW} y2={lvl.y} stroke={colors.border.chartSplitLine} strokeWidth={1} strokeDasharray="3 3" />
              <SvgText x={chartWidth - 2} y={lvl.y + 3} fill={colors.ink.subtle} fontSize={9.5} textAnchor="end">
                {formatAxisPrice(lvl.val)}
              </SvgText>
            </React.Fragment>
          ))}
          <Line x1={PAD_LEFT} y1={VOL_TOP - 3} x2={PAD_LEFT + plotW} y2={VOL_TOP - 3} stroke={colors.border.default} strokeWidth={0.8} />

          {geometry.maxVol > 0
            ? geometry.coords.map((c, idx) => {
                if (c.vol <= 0) return null;
                const h = Math.max(1.5, Number(((c.vol / geometry.maxVol) * volH).toFixed(2)));
                return (
                  <Rect
                    key={`v-${idx}`}
                    x={Number((c.x - barW / 2).toFixed(2))}
                    y={Number((VOL_BOTTOM - h).toFixed(2))}
                    width={Number(barW.toFixed(2))}
                    height={h}
                    fill={c.isUp ? colors.market.up : colors.market.down}
                    fillOpacity={0.34}
                  />
                );
              })
            : null}

          {geometry.areaPath ? <Path d={geometry.areaPath} fill={`url(#${gradId})`} /> : null}
          {geometry.warningLineY !== null ? (
            <Line x1={PAD_LEFT} y1={geometry.warningLineY} x2={PAD_LEFT + plotW} y2={geometry.warningLineY} stroke={colors.risk.high} strokeWidth={1.1} strokeDasharray="4 3" />
          ) : null}
          {geometry.coords.length >= 2 ? (
            <Polyline points={geometry.polyline} fill="none" stroke={lineColor} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
          ) : null}

          {geometry.coords.map((c, idx) => {
            const hasM = modelByDate.has(c.pt.trade_date);
            const hasR = regByDate.has(c.pt.trade_date);
            if (!hasM && !hasR) return null;
            return (
              <React.Fragment key={`mk-${idx}`}>
                {hasM ? (
                  <Polygon points={`${c.x},${c.y - 6} ${c.x + 5.5},${c.y} ${c.x},${c.y + 6} ${c.x - 5.5},${c.y}`} fill={colors.risk.high} stroke={colors.surface.surface} strokeWidth={1.4} />
                ) : null}
                {hasR ? (
                  <Polygon points={`${c.x},${c.y - 6.5} ${c.x + 5.5},${c.y + 4.5} ${c.x - 5.5},${c.y + 4.5}`} fill={colors.risk.mid} stroke={colors.surface.surface} strokeWidth={1.4} />
                ) : null}
              </React.Fragment>
            );
          })}

          <Line x1={activeCoord.x} y1={PRICE_TOP} x2={activeCoord.x} y2={VOL_BOTTOM} stroke={colors.border.strong} strokeWidth={1} strokeDasharray="3 3" />
          <Circle cx={activeCoord.x} cy={activeCoord.y} r={4.2} fill={lineColor} stroke={colors.surface.surface} strokeWidth={1.8} />
        </Svg>

        <View style={[styles.touchOverlay, { left: PAD_LEFT, width: plotW, height: CHART_HEIGHT }]}>
          {Array.from({ length: bucketCount }).map((_, idx) => (
            <Pressable
              key={idx}
              testID={`${testID}-bucket-${idx}`}
              onPress={() => handleSelectBucket(idx)}
              accessibilityRole="button"
              accessibilityLabel={`Kiểm tra mức giá đoạn ${idx + 1} trên ${bucketCount}`}
              style={styles.touchSlice}
            />
          ))}
        </View>
      </View>

      <View style={[styles.tfRow, { gap: spacing[1] }]}>
        {TIMEFRAME_OPTIONS.map((tf) => {
          const active = tf === timeframe;
          return (
            <Pressable
              key={tf}
              testID={`${testID}-tf-${tf}`}
              onPress={() => {
                if (!active) {
                  void triggerFilterToggleHaptic();
                  setTimeframe(tf);
                  setInspectedDate(null);
                }
              }}
              accessibilityRole="tab"
              accessibilityLabel={`Khung thời gian ${tf}`}
              accessibilityState={{ selected: active }}
              style={[
                styles.tfPill,
                { backgroundColor: active ? colors.brand.accentSoft : "transparent", borderColor: active ? colors.brand.accentInk : colors.border.default, borderRadius: radius.pill },
              ]}
            >
              <Text style={[...monoCaption, { color: active ? colors.brand.accentInk : colors.ink.muted, fontWeight: active ? "700" : "600" }]}>
                {tf}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {warningChips.length > 0 ? (
        <View
          testID={`${testID}-warning-strip`}
          style={[styles.warningStripWrap, { borderTopColor: colors.border.default, paddingTop: spacing[2], gap: spacing["1_5"] }]}
        >
          <Text style={[sansCaption, { color: colors.ink.muted, fontWeight: "600" }]}>
            {`Biến động sau mốc cảnh báo đầu (${formatDateVi(overlay?.earliest_warning_summary?.warning_date)} · Giá nền ${formatVndPerShareVi(overlay?.earliest_warning_summary?.base_close_adj)} VND)`}
          </Text>
          <View style={[styles.warningChipsRow, { gap: spacing["1_5"] }]}>
            {warningChips.map((chip) => {
              const isNeg = isFiniteNum(chip.pct) && chip.pct < 0;
              const isPos = isFiniteNum(chip.pct) && chip.pct > 0;
              return (
                <View
                  key={chip.key}
                  style={[styles.warningChip, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, paddingHorizontal: spacing[2], paddingVertical: spacing["1_5"] }]}
                >
                  <Text numberOfLines={1} style={[sansCaption, { color: colors.ink.subtle }]}>{chip.label}</Text>
                  <Text numberOfLines={1} style={[...monoCaption, { color: isNeg ? colors.market.down : isPos ? colors.market.up : colors.ink.primary, fontWeight: "700" }]}>
                    {isFiniteNum(chip.pct) ? formatPercentVi(chip.pct, { alreadyPercent: true, signed: true, decimals: 1 }) : "—"}
                  </Text>
                </View>
              );
            })}
          </View>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { borderWidth: 1, borderCurve: "continuous" },
  emptyNotice: { borderWidth: 1, borderCurve: "continuous" },
  hudTopRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" },
  hudDateCluster: { flexDirection: "row", alignItems: "center" },
  liveDot: { width: 7, height: 7 },
  returnPill: { paddingHorizontal: 6, paddingVertical: 2, borderCurve: "continuous" },
  hudMetaRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  markerBanner: { borderWidth: 1, borderCurve: "continuous" },
  canvasWrap: { width: "100%", position: "relative", overflow: "hidden" },
  touchOverlay: { position: "absolute", top: 0, flexDirection: "row" },
  touchSlice: { flex: 1, height: "100%" },
  tfRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  tfPill: { flex: 1, minHeight: 30, borderWidth: 1, alignItems: "center", justifyContent: "center" },
  warningStripWrap: { borderTopWidth: StyleSheet.hairlineWidth },
  warningChipsRow: { flexDirection: "row", flexWrap: "wrap" },
  warningChip: { flex: 1, minWidth: "46%", borderWidth: StyleSheet.hairlineWidth, borderCurve: "continuous", gap: 2 },
});
