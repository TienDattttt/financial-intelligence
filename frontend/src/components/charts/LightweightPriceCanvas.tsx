"use client";

import * as React from "react";
import {
  AreaSeries,
  ColorType,
  createChart,
  createSeriesMarkers,
  CrosshairMode,
  HistogramSeries,
  LineStyle,
  type AreaData,
  type HistogramData,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import { BarChart3, Download, Maximize2, Table2 } from "lucide-react";
import { buildSafeExportFilename } from "@/components/charts/EChartBox";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  formatCreditTrio,
  formatDateBasisLabel,
  formatRegulatoryEventStage,
  formatRegulatoryEventType,
} from "@/lib/domain-labels";
import { type ChartPalette, useChartTheme } from "@/lib/echarts-theme";
import {
  buildCsvContent,
  formatDateVi,
  formatMultiple,
  formatNumber,
  formatPercent,
  formatVndBillions,
  formatVndPerShare,
} from "@/lib/format";
import type {
  CompanyMarketOverlayResponse,
  ModelRiskMarker,
  PriceOverlayPoint,
  RegulatoryEventMarker,
} from "@/lib/market-overlay-types";
import { cn } from "@/lib/utils";

export type LightweightPriceRange = "1Y" | "3Y" | "5Y" | "ALL";

export interface PreparedLightweightOverlay {
  orderedPoints: PriceOverlayPoint[];
  pointByDate: Map<string, PriceOverlayPoint>;
  modelMarkersByDate: Map<string, ModelRiskMarker[]>;
  regMarkersByDate: Map<string, RegulatoryEventMarker[]>;
  areaData: AreaData<Time>[];
  volumeData: HistogramData<Time>[];
  hasVolume: boolean;
  markers: SeriesMarker<Time>[];
}

export function normalizeLightweightTimeToIso(
  time: Time | undefined,
): string | null {
  if (time === undefined || time === null) return null;
  if (typeof time === "string") return time.slice(0, 10);
  if (typeof time === "number") {
    const dt = new Date(time * 1000);
    if (Number.isNaN(dt.getTime())) return null;
    return dt.toISOString().slice(0, 10);
  }
  if (typeof time === "object" && "year" in time && "month" in time && "day" in time) {
    const y = String(time.year).padStart(4, "0");
    const m = String(time.month).padStart(2, "0");
    const d = String(time.day).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }
  return null;
}

export function formatCompactVolumeVi(volume: number | null | undefined): string {
  if (typeof volume !== "number" || !Number.isFinite(volume) || volume < 0) {
    return "-";
  }
  if (volume >= 1_000_000_000) {
    return `${formatNumber(volume / 1_000_000_000, 2)} tỷ`;
  }
  if (volume >= 1_000_000) {
    return `${formatNumber(volume / 1_000_000, 2)} tr`;
  }
  if (volume >= 1_000) {
    return `${formatNumber(volume / 1_000, 1)} N`;
  }
  return formatNumber(volume, 0);
}

export function computeLightweightVisibleRange(
  dates: readonly string[],
  range: LightweightPriceRange,
): { from: Time; to: Time } | null {
  if (range === "ALL" || dates.length <= 1) return null;
  const latest = dates[dates.length - 1];
  const parts = latest.slice(0, 10).split("-");
  if (parts.length !== 3) return null;
  const yearNum = Number(parts[0]);
  if (!Number.isFinite(yearNum)) return null;
  const yearsBack = range === "1Y" ? 1 : range === "3Y" ? 3 : 5;
  const cutoffIso = `${String(yearNum - yearsBack).padStart(4, "0")}-${parts[1]}-${parts[2]}`;
  const firstIdx = dates.findIndex((d) => d >= cutoffIso);
  if (firstIdx <= 0) return null;
  return {
    from: dates[firstIdx] as Time,
    to: latest as Time,
  };
}

export function buildLightweightPriceSeries(
  overlay: CompanyMarketOverlayResponse | null | undefined,
  palette: ChartPalette,
  theme: "light" | "dark",
): PreparedLightweightOverlay {
  const rawSeries = overlay?.price_series ?? [];
  const byDate = new Map<string, PriceOverlayPoint>();
  for (const pt of rawSeries) {
    const dt = pt.trade_date.slice(0, 10);
    if (Number.isFinite(pt.close_adj)) {
      byDate.set(dt, { ...pt, trade_date: dt });
    }
  }
  const orderedPoints = Array.from(byDate.values()).sort((a, b) =>
    a.trade_date.localeCompare(b.trade_date),
  );

  const upVolColor =
    theme === "dark" ? "rgba(52, 211, 153, 0.34)" : "rgba(22, 101, 52, 0.26)";
  const downVolColor =
    theme === "dark" ? "rgba(248, 113, 113, 0.34)" : "rgba(153, 27, 27, 0.26)";

  const areaData: AreaData<Time>[] = [];
  const volumeData: HistogramData<Time>[] = [];
  let hasVolume = false;

  for (let i = 0; i < orderedPoints.length; i += 1) {
    const pt = orderedPoints[i];
    const prev = i > 0 ? orderedPoints[i - 1] : null;
    areaData.push({
      time: pt.trade_date as Time,
      value: pt.close_adj,
    });
    const vol =
      typeof pt.volume === "number" && Number.isFinite(pt.volume) && pt.volume > 0
        ? pt.volume
        : 0;
    if (vol > 0) hasVolume = true;
    const isUp = !prev || pt.close_adj >= prev.close_adj;
    volumeData.push({
      time: pt.trade_date as Time,
      value: vol,
      color: isUp ? upVolColor : downVolColor,
    });
  }

  const modelMarkersByDate = new Map<string, ModelRiskMarker[]>();
  const regMarkersByDate = new Map<string, RegulatoryEventMarker[]>();
  const markers: SeriesMarker<Time>[] = [];

  for (const mm of overlay?.model_markers ?? []) {
    const dt = mm.aligned_trade_date?.slice(0, 10);
    if (!dt || !byDate.has(dt)) continue;
    const list = modelMarkersByDate.get(dt) ?? [];
    list.push(mm);
    modelMarkersByDate.set(dt, list);
    markers.push({
      time: dt as Time,
      position: "aboveBar",
      color: mm.risk_tier === "R5" ? palette.riskHigh : palette.riskMid,
      shape: "arrowDown",
      text: mm.risk_tier,
    });
  }

  for (const rm of overlay?.regulatory_markers ?? []) {
    const dt = rm.aligned_trade_date?.slice(0, 10);
    if (!dt || !byDate.has(dt)) continue;
    const list = regMarkersByDate.get(dt) ?? [];
    list.push(rm);
    regMarkersByDate.set(dt, list);
    const evMeta = formatRegulatoryEventType(rm.event_type);
    markers.push({
      time: dt as Time,
      position: "belowBar",
      color: palette.riskHigh,
      shape: "circle",
      text: evMeta.shortLabel,
    });
  }

  markers.sort((a, b) => String(a.time).localeCompare(String(b.time)));

  return {
    orderedPoints,
    pointByDate: byDate,
    modelMarkersByDate,
    regMarkersByDate,
    areaData,
    volumeData,
    hasVolume,
    markers,
  };
}

function formatPctBadge(pct: number | null | undefined): string {
  if (typeof pct !== "number" || !Number.isFinite(pct)) return "-";
  return formatPercent(pct / 100, { signed: true, decimals: 1 });
}

interface CrosshairHudProps {
  point: PriceOverlayPoint | null;
  isHovered: boolean;
  modelMarkers: readonly ModelRiskMarker[];
  regMarkers: readonly RegulatoryEventMarker[];
}

const CrosshairHud = React.memo(function CrosshairHud({
  point,
  isHovered,
  modelMarkers,
  regMarkers,
}: CrosshairHudProps) {
  if (!point) return null;

  const hasPe =
    point.pe_ttm !== null && (point.pe_flag === null || point.pe_flag === "VALID");
  const hasPb =
    point.pb_ratio !== null && (point.pb_flag === null || point.pb_flag === "VALID");
  const hasDtd =
    typeof point.merton_dtd === "number" &&
    Number.isFinite(point.merton_dtd) &&
    (point.dtd_flag === undefined || point.dtd_flag === null || point.dtd_flag === "VALID");

  return (
    <div
      className="mb-2 rounded-md border border-border/80 bg-canvas/80 px-2.5 py-1.5 text-[11px] leading-4"
      aria-live="polite"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="inline-flex items-center gap-1 font-medium text-ink">
          <span
            className={cn(
              "size-1.5 rounded-full",
              isHovered ? "bg-accent-ink" : "bg-ink-subtle",
            )}
            aria-hidden="true"
          />
          <span className="num font-mono">{formatDateVi(point.trade_date)}</span>
        </span>
        <span className="text-ink-muted">
          Giá ĐC:{" "}
          <strong className="num font-semibold text-ink">
            {formatVndPerShare(point.close_adj)}
          </strong>
        </span>
        <span className="text-ink-muted">
          Giá gốc:{" "}
          <strong className="num font-medium text-ink">
            {formatVndPerShare(point.close_raw)}
          </strong>
        </span>
        {point.volume > 0 ? (
          <span className="text-ink-muted">
            KL:{" "}
            <strong className="num font-medium text-ink">
              {formatCompactVolumeVi(point.volume)}
            </strong>
          </span>
        ) : null}
        <span className="text-ink-muted">
          Drawdown:{" "}
          <strong
            className={cn(
              "num font-semibold",
              point.running_drawdown_pct < -0.05 ? "text-risk-high" : "text-ink",
            )}
          >
            {formatPctBadge(point.running_drawdown_pct)}
          </strong>
        </span>
        {point.market_cap_vnd !== null ? (
          <span className="hidden text-ink-muted sm:inline">
            VH:{" "}
            <strong className="num font-medium text-ink">
              {formatVndBillions(point.market_cap_vnd, { decimals: 1 })} tỷ
            </strong>
          </span>
        ) : null}
        {hasPe ? (
          <span className="hidden text-ink-muted md:inline">
            P/E:{" "}
            <strong className="num font-medium text-ink">
              {formatMultiple(point.pe_ttm, 2)}
            </strong>
          </span>
        ) : null}
        {hasPb ? (
          <span className="hidden text-ink-muted md:inline">
            P/B:{" "}
            <strong className="num font-medium text-ink">
              {formatMultiple(point.pb_ratio, 2)}
            </strong>
          </span>
        ) : null}
        {hasDtd ? (
          <span className="hidden text-ink-muted lg:inline">
            DTD:{" "}
            <strong className="num font-medium text-ink">
              {formatNumber(point.merton_dtd, 2)} σ
            </strong>
          </span>
        ) : null}
      </div>

      {modelMarkers.length > 0 || regMarkers.length > 0 ? (
        <div className="mt-1.5 flex flex-wrap gap-2 border-t border-border/70 pt-1.5">
          {modelMarkers.map((mm, idx) => {
            const trio = formatCreditTrio({
              risk_tier: mm.risk_tier,
              risk_market_percentile: mm.risk_market_percentile,
              calibrated_distress_prob: mm.calibrated_distress_prob,
              relative_risk_lift: mm.relative_risk_lift,
            });
            const t90 = mm.drawdowns?.horizons?.["T+90d"]?.return_pct;
            const t365 = mm.drawdowns?.horizons?.["T+365d"]?.return_pct;
            return (
              <span
                key={`mm-${mm.marker_kind}-${idx}`}
                className="inline-flex flex-wrap items-center gap-1.5 rounded border border-risk-high/30 bg-risk-high-soft/70 px-2 py-0.5 text-[11px] text-ink"
              >
                <strong className="text-risk-high">Mô hình nâng lên {mm.risk_tier}</strong>
                <span className="text-ink-muted">
                  ({formatDateBasisLabel(mm.date_basis)}: {formatDateVi(mm.disclosure_date)})
                </span>
                <span className="num font-medium">XS 1Y: {trio.pdLabel}</span>
                {t90 !== null && t90 !== undefined ? (
                  <span className="num">T+90d: {formatPctBadge(t90)}</span>
                ) : null}
                {t365 !== null && t365 !== undefined ? (
                  <span className="num">T+365d: {formatPctBadge(t365)}</span>
                ) : null}
              </span>
            );
          })}
          {regMarkers.map((rm, idx) => {
            const evMeta = formatRegulatoryEventType(rm.event_type);
            const stageLabel = formatRegulatoryEventStage(rm.event_stage);
            const toCur = rm.drawdowns?.to_current?.return_pct;
            return (
              <span
                key={`rm-${rm.event_type}-${idx}`}
                className="inline-flex flex-wrap items-center gap-1.5 rounded border border-risk-high/30 bg-risk-high-soft/70 px-2 py-0.5 text-[11px] text-ink"
              >
                <strong className="text-risk-high">{evMeta.label}</strong>
                <span className="text-ink-muted">
                  ({stageLabel} · {formatDateVi(rm.event_date)})
                </span>
                {toCur !== null && toCur !== undefined ? (
                  <span className="num font-medium">Đến hiện tại: {formatPctBadge(toCur)}</span>
                ) : null}
              </span>
            );
          })}
        </div>
      ) : null}
    </div>
  );
});

export interface LightweightPriceCanvasProps {
  title: string;
  subtitle?: string;
  sourceCaption?: string;
  overlay: CompanyMarketOverlayResponse | null | undefined;
  range: LightweightPriceRange;
  height?: number;
  headerRight?: React.ReactNode;
  emptyMessage: string;
  tableHeaders: readonly string[];
  tableRows: readonly (readonly React.ReactNode[])[];
  className?: string;
}

function LightweightPriceCanvasInner({
  title,
  subtitle,
  sourceCaption = "Nguồn: Dữ liệu giá giao dịch cuối ngày (EOD), BCTC công bố & Sổ sự kiện pháp lý · FinIntel",
  overlay,
  range,
  height = 380,
  headerRight,
  emptyMessage,
  tableHeaders,
  tableRows,
  className,
}: LightweightPriceCanvasProps) {
  const { theme, palette } = useChartTheme();
  const [showTable, setShowTable] = React.useState(false);
  const [hoveredDate, setHoveredDate] = React.useState<string | null>(null);

  const containerRef = React.useRef<HTMLDivElement | null>(null);
  const chartRef = React.useRef<IChartApi | null>(null);
  const areaSeriesRef = React.useRef<ISeriesApi<"Area"> | null>(null);
  const volumeSeriesRef = React.useRef<ISeriesApi<"Histogram"> | null>(null);
  const markersApiRef = React.useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const warningLineRef = React.useRef<IPriceLine | null>(null);

  const prepared = React.useMemo(
    () => buildLightweightPriceSeries(overlay, palette, theme),
    [overlay, palette, theme],
  );
  const isEmpty = prepared.orderedPoints.length === 0;
  const orderedDates = React.useMemo(
    () => prepared.orderedPoints.map((p) => p.trade_date),
    [prepared.orderedPoints],
  );

  const paletteRef = React.useRef(palette);
  React.useEffect(() => {
    paletteRef.current = palette;
  }, [palette]);

  // 1. Mount Lightweight Charts v5 canvas instance once while chart view is visible
  React.useEffect(() => {
    if (showTable || isEmpty || !containerRef.current) {
      if (chartRef.current) {
        chartRef.current.remove();
        chartRef.current = null;
        areaSeriesRef.current = null;
        volumeSeriesRef.current = null;
        markersApiRef.current = null;
        warningLineRef.current = null;
      }
      return;
    }

    const el = containerRef.current;
    // Guard for headless jsdom environments where Canvas2D context is absent
    if (
      typeof window === "undefined" ||
      (typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent))
    ) {
      return;
    }

    const p = paletteRef.current;
    const chart = createChart(el, {
      width: Math.max(240, el.clientWidth || 640),
      height,
      layout: {
        background: { type: ColorType.Solid, color: p.surface },
        textColor: p.inkMuted,
        fontFamily: p.fontFamily,
        fontSize: 11,
        attributionLogo: false,
        panes: {
          separatorColor: p.border,
          separatorHoverColor: p.borderStrong,
          enableResize: false,
        },
      },
      grid: {
        vertLines: { color: p.splitLine, style: LineStyle.Dotted },
        horzLines: { color: p.splitLine },
      },
      crosshair: {
        mode: CrosshairMode.Magnet,
        vertLine: {
          color: p.borderStrong,
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: p.company,
        },
        horzLine: {
          color: p.borderStrong,
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: p.company,
        },
      },
      rightPriceScale: {
        borderColor: p.border,
        scaleMargins: { top: 0.1, bottom: 0.08 },
      },
      timeScale: {
        borderColor: p.border,
        timeVisible: false,
        rightOffset: 4,
        minBarSpacing: 1.5,
      },
      localization: {
        locale: "vi-VN",
        dateFormat: "dd/MM/yyyy",
      },
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: false,
      },
      handleScale: {
        mouseWheel: true,
        pinch: true,
        axisPressedMouseMove: true,
      },
    });

    const areaSeries = chart.addSeries(
      AreaSeries,
      {
        lineColor: p.company,
        topColor: p.companyAreaTop,
        bottomColor: p.companyAreaBottom,
        lineWidth: 2,
        crosshairMarkerVisible: true,
        crosshairMarkerRadius: 4,
        crosshairMarkerBorderWidth: 2,
        crosshairMarkerBorderColor: p.surface,
        crosshairMarkerBackgroundColor: p.company,
        lastValueVisible: true,
        priceLineVisible: true,
        priceLineColor: p.company,
        priceLineStyle: LineStyle.Dotted,
        priceFormat: {
          type: "custom",
          minMove: 10,
          formatter: (val: number) => formatVndPerShare(val),
        },
      },
      0,
    );

    const markersApi = createSeriesMarkers(areaSeries, []);

    chartRef.current = chart;
    areaSeriesRef.current = areaSeries;
    markersApiRef.current = markersApi;
    volumeSeriesRef.current = null;
    warningLineRef.current = null;

    // Coalesce crosshair updates to at most 1 per animation frame
    let hoverRafId: number | null = null;
    let pendingDate: string | null = null;
    const handleCrosshairMove = (param: { time?: Time }) => {
      pendingDate = normalizeLightweightTimeToIso(param.time);
      if (hoverRafId !== null) return;
      hoverRafId = window.requestAnimationFrame(() => {
        hoverRafId = null;
        setHoveredDate((prev) => (prev === pendingDate ? prev : pendingDate));
      });
    };
    chart.subscribeCrosshairMove(handleCrosshairMove);

    let resizeRafId: number | null = null;
    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width;
      if (!width || width < 100) return;
      if (resizeRafId !== null) return;
      resizeRafId = window.requestAnimationFrame(() => {
        resizeRafId = null;
        if (chartRef.current === chart) {
          chart.applyOptions({ width: Math.floor(width) });
        }
      });
    });
    observer.observe(el);

    return () => {
      if (hoverRafId !== null) window.cancelAnimationFrame(hoverRafId);
      if (resizeRafId !== null) window.cancelAnimationFrame(resizeRafId);
      observer.disconnect();
      chart.unsubscribeCrosshairMove(handleCrosshairMove);
      chart.remove();
      chartRef.current = null;
      areaSeriesRef.current = null;
      volumeSeriesRef.current = null;
      markersApiRef.current = null;
      warningLineRef.current = null;
    };
  }, [height, isEmpty, showTable]);

  // 2. Apply Light/Dark theme smoothly without recreating canvas
  React.useEffect(() => {
    const chart = chartRef.current;
    const areaSeries = areaSeriesRef.current;
    if (!chart || !areaSeries) return;

    chart.applyOptions({
      layout: {
        background: { type: ColorType.Solid, color: palette.surface },
        textColor: palette.inkMuted,
        fontFamily: palette.fontFamily,
        panes: {
          separatorColor: palette.border,
          separatorHoverColor: palette.borderStrong,
        },
      },
      grid: {
        vertLines: { color: palette.splitLine },
        horzLines: { color: palette.splitLine },
      },
      crosshair: {
        vertLine: {
          color: palette.borderStrong,
          labelBackgroundColor: palette.company,
        },
        horzLine: {
          color: palette.borderStrong,
          labelBackgroundColor: palette.company,
        },
      },
      rightPriceScale: { borderColor: palette.border },
      timeScale: { borderColor: palette.border },
    });

    areaSeries.applyOptions({
      lineColor: palette.company,
      topColor: palette.companyAreaTop,
      bottomColor: palette.companyAreaBottom,
      crosshairMarkerBorderColor: palette.surface,
      crosshairMarkerBackgroundColor: palette.company,
      priceLineColor: palette.company,
    });
  }, [palette]);

  // 3. Push series data, native v5 Volume sub-pane, markers, and early-warning reference line
  React.useEffect(() => {
    const chart = chartRef.current;
    const areaSeries = areaSeriesRef.current;
    const markersApi = markersApiRef.current;
    if (!chart || !areaSeries || !markersApi || isEmpty) return;

    areaSeries.setData(prepared.areaData);
    markersApi.setMarkers(prepared.markers);

    if (prepared.hasVolume) {
      if (!volumeSeriesRef.current) {
        const volSeries = chart.addSeries(
          HistogramSeries,
          {
            priceFormat: {
              type: "custom",
              minMove: 1,
              formatter: (val: number) => formatCompactVolumeVi(val),
            },
            lastValueVisible: false,
            priceLineVisible: false,
          },
          1,
        );
        volumeSeriesRef.current = volSeries;
        const panes = chart.panes();
        if (panes.length >= 2) {
          panes[0]?.setStretchFactor(0.76);
          panes[1]?.setStretchFactor(0.24);
        }
      }
      volumeSeriesRef.current.setData(prepared.volumeData);
    } else if (volumeSeriesRef.current) {
      chart.removeSeries(volumeSeriesRef.current);
      volumeSeriesRef.current = null;
    }

    if (warningLineRef.current) {
      areaSeries.removePriceLine(warningLineRef.current);
      warningLineRef.current = null;
    }
    const baseWarningPrice = overlay?.earliest_warning_summary?.base_close_adj;
    if (typeof baseWarningPrice === "number" && Number.isFinite(baseWarningPrice)) {
      warningLineRef.current = areaSeries.createPriceLine({
        price: baseWarningPrice,
        color: palette.riskHigh,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: "Mốc cảnh báo đầu",
      });
    }
  }, [isEmpty, overlay?.earliest_warning_summary?.base_close_adj, palette.riskHigh, prepared]);

  // 4. Sync visible range when user switches 1Y / 3Y / 5Y / ALL
  React.useEffect(() => {
    const chart = chartRef.current;
    if (!chart || isEmpty) return;
    const visible = computeLightweightVisibleRange(orderedDates, range);
    if (visible) {
      try {
        chart.timeScale().setVisibleRange(visible);
      } catch {
        chart.timeScale().fitContent();
      }
    } else {
      chart.timeScale().fitContent();
    }
  }, [isEmpty, orderedDates, range]);

  const handleFitContent = React.useCallback(() => {
    chartRef.current?.timeScale().fitContent();
  }, []);

  const handleExportPng = React.useCallback(() => {
    const chart = chartRef.current;
    if (!chart || showTable || isEmpty) return;
    const screenshot = chart.takeScreenshot(true, false);
    const dataUrl = screenshot.toDataURL("image/png");
    const link = document.createElement("a");
    link.href = dataUrl;
    link.download = buildSafeExportFilename(title);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  }, [isEmpty, showTable, title]);

  const hasTableData = tableHeaders.length > 0 && tableRows.length > 0;
  const handleExportCsv = React.useCallback(() => {
    if (!showTable || isEmpty || !hasTableData) return;
    const csv = buildCsvContent(
      tableHeaders,
      tableRows.map((row) => row.map((c) => (typeof c === "string" || typeof c === "number" ? String(c) : ""))),
    );
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = buildSafeExportFilename(title).replace(/\.png$/, ".csv");
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }, [hasTableData, isEmpty, showTable, tableHeaders, tableRows, title]);

  const latestPoint = prepared.orderedPoints[prepared.orderedPoints.length - 1] ?? null;
  const activePoint =
    (hoveredDate ? prepared.pointByDate.get(hoveredDate) : null) ?? latestPoint;
  const activeModelMarkers = activePoint
    ? prepared.modelMarkersByDate.get(activePoint.trade_date) ?? []
    : [];
  const activeRegMarkers = activePoint
    ? prepared.regMarkersByDate.get(activePoint.trade_date) ?? []
    : [];

  return (
    <Card className={cn("overflow-hidden rounded-lg shadow-xs transition-colors duration-150", className)}>
      <CardHeader className="flex-wrap gap-2 py-2.5">
        <div className="min-w-0">
          <CardTitle className="text-[14px] leading-5">{title}</CardTitle>
          {subtitle ? (
            <p className="mt-0.5 text-xs text-ink-muted">{subtitle}</p>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {headerRight}
          {!isEmpty && !showTable ? (
            <Button
              type="button"
              variant="outline"
              size="xs"
              onClick={handleFitContent}
              title="Vừa khung toàn bộ chuỗi giá vào khung nhìn"
              aria-label="Vừa khung toàn bộ chuỗi giá"
            >
              <Maximize2 className="size-3" />
              <span className="hidden sm:inline">Vừa khung</span>
            </Button>
          ) : null}
          {!isEmpty ? (
            <Button
              type="button"
              variant="outline"
              size="xs"
              onClick={() => setShowTable((v) => !v)}
              aria-pressed={showTable}
            >
              {showTable ? (
                <>
                  <BarChart3 className="size-3" />
                  <span>Xem biểu đồ</span>
                </>
              ) : (
                <>
                  <Table2 className="size-3" />
                  <span>Xem dạng bảng</span>
                </>
              )}
            </Button>
          ) : null}
          {!isEmpty ? (
            showTable ? (
              <Button
                type="button"
                variant="outline"
                size="xs"
                onClick={handleExportCsv}
                disabled={!hasTableData}
                title="Tải xuống dữ liệu bảng dạng CSV"
                aria-label={`Xuất CSV: ${title}`}
              >
                <Download className="size-3" />
                <span>Xuất CSV</span>
              </Button>
            ) : (
              <Button
                type="button"
                variant="outline"
                size="xs"
                onClick={handleExportPng}
                title="Tải xuống biểu đồ dạng ảnh PNG"
                aria-label={`Xuất PNG: ${title}`}
              >
                <Download className="size-3" />
                <span>Xuất PNG</span>
              </Button>
            )
          ) : null}
        </div>
      </CardHeader>

      <CardContent className="p-3 sm:p-4">
        {isEmpty ? (
          <div
            className="flex items-center justify-center rounded-lg border border-dashed border-border bg-canvas/50 px-4 text-center text-xs text-ink-muted"
            style={{ height }}
          >
            {emptyMessage}
          </div>
        ) : showTable ? (
          <div className="max-h-[360px] overflow-auto rounded-lg border border-border">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-border bg-surface-muted/70 text-ink-muted">
                  {tableHeaders.map((hdr, idx) => (
                    <th
                      key={`${hdr}-${idx}`}
                      scope="col"
                      className={cn(
                        "sticky top-0 bg-surface-muted px-2.5 py-2 font-semibold",
                        idx === 0 ? "text-left" : "text-right",
                      )}
                    >
                      {hdr}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {tableRows.map((row, rIdx) => (
                  <tr
                    key={rIdx}
                    className="border-b border-border/60 transition-colors duration-150 hover:bg-surface-muted/40"
                  >
                    {row.map((cell, cIdx) => (
                      <td
                        key={cIdx}
                        className={cn(
                          "px-2.5 py-1.5",
                          cIdx === 0
                            ? "text-left font-medium text-ink"
                            : "num text-right text-ink",
                        )}
                      >
                        {cell}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div>
            <CrosshairHud
              point={activePoint}
              isHovered={Boolean(hoveredDate && activePoint)}
              modelMarkers={activeModelMarkers}
              regMarkers={activeRegMarkers}
            />
            <div
              ref={containerRef}
              onDoubleClick={handleFitContent}
              className="w-full overflow-hidden rounded-md border border-border/70 bg-surface [contain:layout_style]"
              style={{ height }}
              role="img"
              aria-label={title}
            />
          </div>
        )}

        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-border/50 pt-1.5 text-[11px] text-ink-subtle">
          <span>{sourceCaption}</span>
          {!isEmpty && !showTable ? (
            <span className="hidden sm:inline">
              Cuộn chuột để phóng to · Kéo ngang để dịch chuyển · Nhấp đúp để vừa khung
            </span>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );
}

export const LightweightPriceCanvas = React.memo(LightweightPriceCanvasInner);
