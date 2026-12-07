"use client";

import * as React from "react";
import { EChartBox, type EChartsOption } from "@/components/charts/EChartBox";
import { Select } from "@/components/ui/primitives";
import {
  type ChartPalette,
  escapeTooltipHtml,
  useChartTheme,
} from "@/lib/echarts-theme";
import { formatNumber, formatPercent, formatVndBillions } from "@/lib/format";
import type { SectorRiskItem } from "@/types/api";

export type TreemapRiskMetric = "distress_prob" | "distress_zone_pct" | "avg_red_flags";

export interface SectorTreemapNode {
  name: string;
  value: number;
  icbCode: string;
  riskMetricValue: number;
  distressShare: number;
  medianDistressProb: number | null;
  avgRedFlags: number;
  distressZoneCount: number;
  beneishFlaggedCount: number;
  highRedFlagCount: number;
  totalDebtSum: number;
  color: string;
}

export interface SectorRiskThresholds {
  mid: number;
  high: number;
  hasSpread: boolean;
}

export function computeSectorRiskThresholds(
  sectors: readonly SectorRiskItem[],
  metric: TreemapRiskMetric,
): SectorRiskThresholds {
  if (metric === "distress_zone_pct") {
    return { mid: 0.1, high: 0.25, hasSpread: true };
  }
  if (metric === "avg_red_flags") {
    return { mid: 0.7, high: 1.5, hasSpread: true };
  }

  const vals = sectors
    .filter((s) => s.issuer_count > 0)
    .map((s) => s.median_distress_prob)
    .filter((p): p is number => typeof p === "number" && Number.isFinite(p))
    .sort((a, b) => a - b);

  if (vals.length === 0) {
    return { mid: 0, high: 0, hasSpread: false };
  }
  const minVal = vals[0];
  const maxVal = vals[vals.length - 1];
  if (vals.length === 1 || minVal === maxVal) {
    return { mid: minVal, high: maxVal, hasSpread: false };
  }
  if (vals.length === 2) {
    return {
      mid: (minVal + maxVal) / 2,
      high: maxVal,
      hasSpread: true,
    };
  }

  let mid = vals[Math.floor((vals.length - 1) * 0.5)];
  let high = vals[Math.ceil((vals.length - 1) * 0.75)];
  if (mid === minVal) {
    const nextAboveMin = vals.find((v) => v > minVal);
    if (nextAboveMin !== undefined) {
      mid = nextAboveMin;
    }
  }
  if (high <= mid) {
    const nextAboveMid = vals.find((v) => v > mid);
    high = nextAboveMid ?? maxVal;
  }
  return { mid, high, hasSpread: true };
}

export function getSectorMetricValue(
  s: SectorRiskItem,
  metric: TreemapRiskMetric,
): number {
  if (metric === "distress_prob") {
    const p = s.median_distress_prob;
    return typeof p === "number" && Number.isFinite(p) ? p * 100 : -1;
  }
  if (metric === "distress_zone_pct") {
    return s.issuer_count > 0 ? (s.distress_zone_count / s.issuer_count) * 100 : 0;
  }
  return s.avg_red_flags;
}

export function getSectorRiskColor(
  s: SectorRiskItem,
  metric: TreemapRiskMetric,
  palette: Pick<ChartPalette, "riskLow" | "riskMid" | "riskHigh" | "neutral">,
  thresholds?: SectorRiskThresholds,
): string {
  if (metric === "distress_prob") {
    const p = s.median_distress_prob;
    if (p === null || p === undefined || !Number.isFinite(p)) return palette.neutral;
    if (!thresholds || !thresholds.hasSpread) return palette.riskMid;
    if (p >= thresholds.high) return palette.riskHigh;
    if (p >= thresholds.mid) return palette.riskMid;
    return palette.riskLow;
  }
  if (metric === "distress_zone_pct") {
    const share = s.issuer_count > 0 ? s.distress_zone_count / s.issuer_count : 0;
    const mid = thresholds?.mid ?? 0.1;
    const high = thresholds?.high ?? 0.25;
    if (share >= high) return palette.riskHigh;
    if (share >= mid) return palette.riskMid;
    return palette.riskLow;
  }
  const mid = thresholds?.mid ?? 0.7;
  const high = thresholds?.high ?? 1.5;
  if (s.avg_red_flags >= high) return palette.riskHigh;
  if (s.avg_red_flags >= mid) return palette.riskMid;
  return palette.riskLow;
}

export function buildSectorTreemapNodes(
  sectors: readonly SectorRiskItem[],
  metric: TreemapRiskMetric,
  palette: Pick<ChartPalette, "riskLow" | "riskMid" | "riskHigh" | "neutral">,
): SectorTreemapNode[] {
  const thresholds = computeSectorRiskThresholds(sectors, metric);
  return [...sectors]
    .filter((s) => s.issuer_count > 0)
    .sort((a, b) => b.issuer_count - a.issuer_count)
    .map((s) => {
      const distressShare =
        s.issuer_count > 0 ? s.distress_zone_count / s.issuer_count : 0;
      const rawMetricVal = getSectorMetricValue(s, metric);
      return {
        name: s.icb_name_level2,
        value: s.issuer_count,
        icbCode: s.icb_code_level2,
        riskMetricValue: rawMetricVal >= 0 ? Number(rawMetricVal.toFixed(2)) : -1,
        distressShare,
        medianDistressProb: s.median_distress_prob ?? null,
        avgRedFlags: s.avg_red_flags,
        distressZoneCount: s.distress_zone_count,
        beneishFlaggedCount: s.beneish_flagged_count,
        highRedFlagCount: s.high_red_flag_count,
        totalDebtSum: s.total_debt_sum,
        color: getSectorRiskColor(s, metric, palette, thresholds),
      };
    });
}

export function buildSectorTreemapTitle(
  sectors: readonly SectorRiskItem[],
  metric: TreemapRiskMetric,
): string {
  const valid = sectors.filter((s) => s.issuer_count > 0);
  if (valid.length === 0) {
    return "Bản đồ quy mô & mật độ rủi ro theo ngành ICB cấp 2";
  }
  const topRisk = [...valid].sort(
    (a, b) => getSectorMetricValue(b, metric) - getSectorMetricValue(a, metric),
  )[0];
  if (!topRisk) return "Bản đồ quy mô & mật độ rủi ro theo ngành ICB cấp 2";

  if (metric === "distress_prob") {
    if (
      topRisk.median_distress_prob === null ||
      topRisk.median_distress_prob === undefined ||
      !Number.isFinite(topRisk.median_distress_prob)
    ) {
      return "Bản đồ quy mô & mật độ rủi ro theo ngành ICB cấp 2";
    }
    return `${topRisk.icb_name_level2} dẫn đầu rủi ro ngành (${formatPercent(topRisk.median_distress_prob)} XS kiệt quệ trung vị)`;
  }
  if (metric === "distress_zone_pct") {
    const share =
      topRisk.issuer_count > 0
        ? topRisk.distress_zone_count / topRisk.issuer_count
        : 0;
    return `${topRisk.icb_name_level2} có tỷ trọng DN vùng nguy cơ cao nhất (${formatPercent(share)})`;
  }
  return `${topRisk.icb_name_level2} ghi nhận mật độ cờ đỏ cao nhất (${formatNumber(topRisk.avg_red_flags, 2)} cờ/DN)`;
}

export function SectorTreemapChart({
  sectors,
  onSelectSector,
}: {
  sectors: readonly SectorRiskItem[];
  onSelectSector: (icbCodeLevel2: string) => void;
}) {
  const [metric, setMetric] = React.useState<TreemapRiskMetric>("distress_prob");
  const { theme, palette } = useChartTheme();

  const treemapPalette = React.useMemo(
    () =>
      theme === "dark"
        ? {
            riskLow: "#155E42",
            riskMid: "#9A5510",
            riskHigh: "#9E2126",
            neutral: "#334155",
          }
        : palette,
    [palette, theme],
  );

  const nodes = React.useMemo(
    () => buildSectorTreemapNodes(sectors, metric, treemapPalette),
    [metric, treemapPalette, sectors],
  );

  const chartTitle = React.useMemo(
    () => buildSectorTreemapTitle(sectors, metric),
    [metric, sectors],
  );

  const tileLabelColor = "#FFFFFF";

  const option = React.useMemo<EChartsOption>(() => {
    const treemapData = nodes.map((node) => ({
      name: node.name,
      value: node.value,
      icbCode: node.icbCode,
      nodeMeta: node,
      itemStyle: {
        color: node.color,
        borderColor: palette.surface,
        borderWidth: 2,
        gapWidth: 2,
      },
    }));

    return {
      tooltip: {
        trigger: "item",
        formatter: (raw: unknown) => {
          const item = raw as { data?: { nodeMeta?: SectorTreemapNode } } | undefined;
          const node = item?.data?.nodeMeta;
          if (!node) return "";
          return [
            `<div style="font-weight:600;margin-bottom:4px">${escapeTooltipHtml(node.name)}</div>`,
            `<div>Số doanh nghiệp (diện tích): <b>${escapeTooltipHtml(node.value)}</b></div>`,
            `<div>Xác suất kiệt quệ (TV): <b>${escapeTooltipHtml(formatPercent(node.medianDistressProb))}</b></div>`,
            `<div>Vùng nguy cơ (Z″ &lt; 1,10): <b>${escapeTooltipHtml(node.distressZoneCount)} DN</b> (${escapeTooltipHtml(formatPercent(node.distressShare))})</div>`,
            `<div>Cờ đỏ trung bình: <b>${escapeTooltipHtml(formatNumber(node.avgRedFlags, 2))}</b> / DN</div>`,
            `<div>Tổng nợ vay ngành: <b>${escapeTooltipHtml(formatVndBillions(node.totalDebtSum))} tỷ</b></div>`,
            `<div style="color:${palette.company};font-size:11px;margin-top:4px">Nhấp vào ô ngành để sàng lọc doanh nghiệp →</div>`,
          ].join("");
        },
      },
      series: [
        {
          name: "Ngành ICB cấp 2",
          type: "treemap",
          roam: false,
          nodeClick: false,
          breadcrumb: { show: false },
          left: 4,
          right: 4,
          top: 6,
          bottom: 6,
          label: {
            show: true,
            color: tileLabelColor,
            fontFamily: palette.fontFamily,
            fontSize: 11,
            fontWeight: 600,
            lineHeight: 15,
            overflow: "truncate",
            ellipsis: "…",
            formatter: (params: unknown) => {
              const p = params as { data?: { nodeMeta?: SectorTreemapNode } };
              const n = p.data?.nodeMeta;
              if (!n) return "";
              const metricStr =
                metric === "distress_prob"
                  ? formatPercent(n.medianDistressProb)
                  : metric === "distress_zone_pct"
                    ? formatPercent(n.distressShare)
                    : `${formatNumber(n.avgRedFlags, 2)} cờ`;
              return `${n.name}\n${n.value} DN · ${metricStr}`;
            },
          },
          labelLayout: (params) => {
            const rect = params.rect;
            if (!rect || rect.width < 68 || rect.height < 38) {
              return { x: -9999, y: -9999, fontSize: 0, hideOverlap: true };
            }
            return {
              hideOverlap: true,
              width: Math.max(40, Math.floor(rect.width - 10)),
            };
          },
          upperLabel: { show: false },
          itemStyle: {
            borderColor: palette.surface,
            borderWidth: 2,
          },
          emphasis: {
            itemStyle: {
              borderColor: palette.ink,
              borderWidth: 2,
            },
          },
          data: treemapData,
        },
      ],
    };
  }, [metric, nodes, palette.company, palette.fontFamily, palette.ink, palette.surface, tileLabelColor]);

  const sortedForTable = React.useMemo(
    () =>
      [...nodes].sort((a, b) => b.riskMetricValue - a.riskMetricValue),
    [nodes],
  );

  const tableHeaders = [
    "Ngành (ICB cấp 2)",
    "Số DN",
    "Vùng nguy cơ",
    "XS kiệt quệ (TV)",
    "Beneish bị gắn cờ",
    "Cờ đỏ TB",
    "Tổng nợ vay (tỷ)",
  ];

  const tableRows = sortedForTable.map((n) => [
    n.name,
    String(n.value),
    `${n.distressZoneCount} (${formatPercent(n.distressShare)})`,
    formatPercent(n.medianDistressProb),
    String(n.beneishFlaggedCount),
    formatNumber(n.avgRedFlags, 2),
    formatVndBillions(n.totalDebtSum),
  ]);

  return (
    <EChartBox
      title={chartTitle}
      subtitle="Diện tích tỷ lệ theo số doanh nghiệp · Màu sắc thể hiện mức độ rủi ro · Nhấp vào ô ngành để mở bảng sàng lọc"
      option={option}
      height={380}
      isEmpty={nodes.length === 0}
      emptyMessage="Chưa có dữ liệu tổng hợp theo ngành cho lát cắt hiện tại."
      tableHeaders={tableHeaders}
      tableRows={tableRows}
      onChartClick={(p) => {
        const data = p.data as { icbCode?: unknown } | undefined;
        if (typeof data?.icbCode === "string" && data.icbCode.length > 0) {
          onSelectSector(data.icbCode);
        }
      }}
      headerRight={
        <div className="flex flex-wrap items-center gap-2">
          <div className="hidden items-center gap-2 text-[11px] text-ink-muted sm:flex">
            <span className="inline-flex items-center gap-1">
              <span className="size-2.5 rounded-xs bg-risk-low" /> Thấp
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="size-2.5 rounded-xs bg-risk-mid" /> Trung bình
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="size-2.5 rounded-xs bg-risk-high" /> Cao
            </span>
          </div>
          <Select
            aria-label="Chọn chỉ tiêu tô màu bản đồ ngành"
            value={metric}
            onChange={(e) => setMetric(e.target.value as TreemapRiskMetric)}
            className="h-7 rounded-md text-xs"
          >
            <option value="distress_prob">Xác suất kiệt quệ (trung vị)</option>
            <option value="distress_zone_pct">Tỷ lệ DN vùng nguy cơ (%)</option>
            <option value="avg_red_flags">Số cờ đỏ trung bình / DN</option>
          </Select>
        </div>
      }
    />
  );
}
