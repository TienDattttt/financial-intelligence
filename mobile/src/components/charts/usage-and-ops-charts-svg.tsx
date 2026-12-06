import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Line, Rect, Text as SvgText } from "react-native-svg";

import type { ApiUsageSummaryResponse, HitlSummaryResponse, PrivateScoreResponse } from "@/api/queries/private-b2b-ops";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatIntegerVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";

const FALLBACK_WIDTH = 312;

const ICB_SECTOR_NAMES_VI: Record<string, string> = {
  "0500": "Dầu khí", "1300": "Hóa chất", "1700": "Tài nguyên cơ bản", "2300": "Xây dựng & Vật liệu",
  "2700": "Hàng & Dịch vụ công nghiệp", "3300": "Ô tô & Phụ tùng", "3500": "Thực phẩm & Đồ uống",
  "3700": "Hàng cá nhân & Gia dụng", "4500": "Y tế", "5300": "Bán lẻ", "5500": "Truyền thông",
  "5700": "Du lịch & Giải trí", "6500": "Viễn thông", "7500": "Điện, Nước & Tiện ích",
  "8600": "Bất động sản", "9500": "Công nghệ thông tin",
};

function useMeasuredWidth(): readonly [number, (e: LayoutChangeEvent) => void] {
  const [width, setWidth] = useState(FALLBACK_WIDTH);
  const onLayout = (e: LayoutChangeEvent) => {
    const next = Math.floor(e.nativeEvent.layout.width);
    if (next > 120 && Math.abs(next - width) >= 2) setWidth(next);
  };
  return [width, onLayout] as const;
}

function formatShortDay(isoDate: string): string {
  const parts = isoDate.slice(0, 10).split("-");
  return parts.length === 3 ? `${parts[2]}/${parts[1]}` : isoDate;
}

/** 1. Private Scoring Stress-Test SVG (Baseline vs Stressed ICR with 1,0x danger line + EBIT/CFO deltas + DuPont chain). */
export function PrivateStressBarSvg({
  stress,
  dupont,
  testID = "s21-private-stress-svg",
}: {
  readonly stress: PrivateScoreResponse["stress_test"];
  readonly dupont?: PrivateScoreResponse["dupont"];
  readonly testID?: string;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [chartWidth, onLayout] = useMeasuredWidth();

  const baseIcr = stress.baseline_interest_coverage ?? null;
  const stressedIcr = stress.stressed_interest_coverage ?? null;
  const maxIcr = Math.max(2, baseIcr ?? 0, stressedIcr ?? 0) * 1.15;
  const trackW = Math.max(80, chartWidth - 8);
  const toIcrX = (v: number) => 4 + (Math.min(maxIcr, Math.max(0, v)) / maxIcr) * trackW;
  const dangerX = toIcrX(1.0);

  const flowRows = [
    { key: "ebit", label: "EBIT (tỷ đ)", base: stress.baseline_ebit_vnd ?? null, stressed: stress.stressed_ebit_vnd ?? null },
    { key: "cfo", label: "CFO (tỷ đ)", base: stress.baseline_cfo_vnd ?? null, stressed: stress.stressed_cfo_vnd ?? null },
  ];
  const maxFlowAbs = Math.max(1, ...flowRows.flatMap((r) => [Math.abs(r.base ?? 0), Math.abs(r.stressed ?? 0)]));

  const dupontSteps = dupont
    ? [
        { label: "Thuế", value: formatNumberVi(dupont.tax_burden, 2) },
        { label: "Lãi vay", value: formatNumberVi(dupont.interest_burden, 2) },
        { label: "Biên EBIT", value: formatPercentVi(dupont.ebit_margin, { decimals: 1 }) },
        { label: "Vòng quay TS", value: formatMultipleVi(dupont.asset_turnover, 2) },
        { label: "Đòn bẩy", value: formatMultipleVi(dupont.equity_multiplier_total, 2) },
      ]
    : [];

  const captionSans = { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize };
  const captionMono = { fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" as const };

  return (
    <View testID={testID} style={{ gap: spacing[3] }}>
      <View onLayout={onLayout} accessible accessibilityRole="image" accessibilityLabel="Biểu đồ hệ số trả lãi vay ICR, EBIT và CFO trước và sau cú sốc" style={styles.chartWrap}>
        <Svg width={chartWidth} height={172} viewBox={`0 0 ${chartWidth} 172`}>
          <SvgText x={4} y={12} fill={colors.ink.primary} fontSize={11} fontWeight="700">Hệ số khả năng trả lãi vay (ICR)</SvgText>
          <SvgText x={chartWidth - 4} y={12} fill={stressedIcr !== null && stressedIcr < 1 ? colors.risk.high : colors.ink.muted} fontSize={10} fontWeight="700" textAnchor="end">
            {`${formatMultipleVi(baseIcr)} → ${formatMultipleVi(stressedIcr)}`}
          </SvgText>
          <Rect x={4} y={20} width={trackW} height={12} rx={3} fill={colors.surface.surfaceMuted} />
          <Rect x={4} y={20} width={Math.max(2, toIcrX(baseIcr ?? 0) - 4)} height={12} rx={3} fill={colors.brand.accentInk} />
          <Rect x={4} y={36} width={trackW} height={12} rx={3} fill={colors.surface.surfaceMuted} />
          <Rect x={4} y={36} width={Math.max(2, toIcrX(stressedIcr ?? 0) - 4)} height={12} rx={3} fill={stressedIcr !== null && stressedIcr < 1 ? colors.risk.high : colors.risk.mid} />
          <Line x1={dangerX} y1={17} x2={dangerX} y2={53} stroke={colors.risk.high} strokeWidth={1.6} strokeDasharray="3 2" />
          <SvgText x={Math.min(chartWidth - 28, Math.max(24, dangerX))} y={64} fill={colors.risk.high} fontSize={9} fontWeight="700" textAnchor="middle">Ngưỡng 1,0×</SvgText>
          {flowRows.map((row, idx) => {
            const y = 78 + idx * 46;
            const baseW = Math.max(2, (Math.abs(row.base ?? 0) / maxFlowAbs) * trackW);
            const strW = Math.max(2, (Math.abs(row.stressed ?? 0) / maxFlowAbs) * trackW);
            const pctDelta = row.base && Math.abs(row.base) > 0 && row.stressed !== null ? (row.stressed - row.base) / Math.abs(row.base) : null;
            const worse = (row.stressed ?? 0) < (row.base ?? 0);
            return (
              <React.Fragment key={row.key}>
                <SvgText x={4} y={y + 11} fill={colors.ink.primary} fontSize={10.5} fontWeight="600">{row.label}</SvgText>
                <SvgText x={chartWidth - 4} y={y + 11} fill={worse ? colors.risk.high : colors.risk.low} fontSize={10} fontWeight="600" textAnchor="end">
                  {`${formatVndBillionsVi(row.base)} → ${formatVndBillionsVi(row.stressed)}${pctDelta !== null ? ` (${formatPercentVi(pctDelta, { signed: true, decimals: 0 })})` : ""}`}
                </SvgText>
                <Rect x={4} y={y + 17} width={trackW} height={18} rx={3} fill={colors.surface.surfaceMuted} />
                <Rect x={4} y={y + 19} width={baseW} height={6} rx={2} fill={colors.brand.accentInk} />
                <Rect x={4} y={y + 27} width={strW} height={6} rx={2} fill={worse ? colors.risk.high : colors.risk.low} />
              </React.Fragment>
            );
          })}
        </Svg>
      </View>

      {dupontSteps.length > 0 ? (
        <View testID={`${testID}-dupont`} style={{ gap: spacing["1_5"] }}>
          <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }}>
            Chuỗi phân rã DuPont 5 nhân tố
          </Text>
          <View style={[styles.dupontRow, { gap: spacing["1_5"] }]}>
            {dupontSteps.map((step, idx) => (
              <React.Fragment key={step.label}>
                <View style={[styles.borderedBox, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: spacing[1] }]}>
                  <Text style={[captionSans, { color: colors.ink.subtle }]}>{step.label}</Text>
                  <Text style={[TABULAR_NUMS_STYLE, captionMono, { color: colors.ink.primary }]}>{step.value}</Text>
                </View>
                <Text style={[captionMono, { color: colors.ink.subtle }]}>{idx === dupontSteps.length - 1 ? "=" : "×"}</Text>
              </React.Fragment>
            ))}
            <View style={[styles.borderedBox, { backgroundColor: colors.brand.accentSoft, borderColor: colors.brand.accentInk, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: spacing[1] }]}>
              <Text style={[captionSans, { color: colors.brand.accentInk, fontWeight: "700" }]}>ROE</Text>
              <Text style={[TABULAR_NUMS_STYLE, captionMono, { color: colors.brand.accentInk }]}>{formatPercentVi(dupont?.roe_total, { decimals: 1 })}</Text>
            </View>
          </View>
        </View>
      ) : null}
    </View>
  );
}

/** 2. B2B 14-Day Daily Usage Stacked Vertical Bar Chart (Requests + ETag 304 Cache Hits + tap-to-inspect HUD). */
export function B2bDailyUsageBarSvg({
  daily,
  testID = "s23-usage-14d-chart",
}: {
  readonly daily: ApiUsageSummaryResponse["daily"];
  readonly testID?: string;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [chartWidth, onLayout] = useMeasuredWidth();
  const [selectedDate, setSelectedDate] = useState<string | null>(null);

  const buckets = useMemo(() => {
    const map = new Map<string, { date: string; requests: number; cacheHits: number; topEndpoint: string; topCount: number }>();
    for (const pt of daily) {
      const key = pt.usage_date.slice(0, 10);
      const curr = map.get(key) ?? { date: key, requests: 0, cacheHits: 0, topEndpoint: pt.endpoint, topCount: 0 };
      curr.requests += Math.max(0, pt.request_count);
      curr.cacheHits += Math.max(0, pt.cache_hits);
      if (pt.request_count >= curr.topCount) {
        curr.topCount = pt.request_count;
        curr.topEndpoint = pt.endpoint;
      }
      map.set(key, curr);
    }
    return Array.from(map.values()).sort((a, b) => a.date.localeCompare(b.date)).slice(-14);
  }, [daily]);

  const activeDay = useMemo(() => buckets.find((b) => b.date === selectedDate) ?? buckets[buckets.length - 1] ?? null, [buckets, selectedDate]);

  if (buckets.length === 0) {
    return (
      <Text testID={`${testID}-empty`} style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>
        Chưa ghi nhận lưu lượng gọi API trong 14 ngày gần đây.
      </Text>
    );
  }

  const maxReq = Math.max(1, ...buckets.map((b) => b.requests));
  const padL = 28;
  const padR = 8;
  const padT = 10;
  const padB = 22;
  const svgH = 132;
  const plotW = Math.max(80, chartWidth - padL - padR);
  const plotH = svgH - padT - padB;
  const slotW = plotW / buckets.length;
  const barW = Math.min(20, Math.max(6, slotW - 5));

  return (
    <View testID={testID} style={{ gap: spacing[2] }}>
      {activeDay ? (
        <View testID={`${testID}-hud`} style={[styles.borderedBox, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing["2_5"], gap: 2 }]}>
          <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }]}>
            {`${formatDateVi(activeDay.date)} · ${formatIntegerVi(activeDay.requests)} lượt gọi · ETag 304: ${formatIntegerVi(activeDay.cacheHits)} (${formatPercentVi(activeDay.requests > 0 ? activeDay.cacheHits / activeDay.requests : 0, { decimals: 0 })})`}
          </Text>
          <Text numberOfLines={1} style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }}>
            {`Endpoint chính: ${activeDay.topEndpoint}`}
          </Text>
        </View>
      ) : null}

      <View onLayout={onLayout} style={styles.chartWrap}>
        <Svg width={chartWidth} height={svgH} viewBox={`0 0 ${chartWidth} ${svgH}`}>
          {[0, 0.5, 1].map((frac) => {
            const y = padT + (1 - frac) * plotH;
            return (
              <React.Fragment key={frac}>
                <Line x1={padL} y1={y} x2={chartWidth - padR} y2={y} stroke={colors.border.chartSplitLine} strokeWidth={1} strokeDasharray="3 3" />
                <SvgText x={padL - 4} y={y + 3} fill={colors.ink.subtle} fontSize={8.5} textAnchor="end">{formatIntegerVi(Math.round(frac * maxReq))}</SvgText>
              </React.Fragment>
            );
          })}
          {buckets.map((b, idx) => {
            const x = padL + idx * slotW + (slotW - barW) / 2;
            const totalH = Math.max(2, (b.requests / maxReq) * plotH);
            const cacheH = b.requests > 0 ? (Math.min(b.requests, b.cacheHits) / maxReq) * plotH : 0;
            const freshH = Math.max(0, totalH - cacheH);
            const baseY = padT + plotH;
            const isActive = activeDay?.date === b.date;
            const showLabel = buckets.length <= 7 || idx === 0 || idx === buckets.length - 1 || idx % 3 === 0;
            return (
              <React.Fragment key={b.date}>
                <Rect x={x} y={baseY - cacheH} width={barW} height={Math.max(0, cacheH)} rx={2} fill={colors.risk.low} opacity={isActive ? 1 : 0.78} />
                <Rect x={x} y={baseY - totalH} width={barW} height={freshH} rx={2} fill={colors.brand.accentInk} opacity={isActive ? 1 : 0.78} />
                {showLabel ? (
                  <SvgText x={x + barW / 2} y={svgH - 5} fill={isActive ? colors.brand.accentInk : colors.ink.subtle} fontSize={8.5} fontWeight={isActive ? "700" : "500"} textAnchor="middle">
                    {formatShortDay(b.date)}
                  </SvgText>
                ) : null}
              </React.Fragment>
            );
          })}
        </Svg>
        <View style={[styles.hitRow, { left: padL, width: plotW, height: svgH }]} pointerEvents="box-none">
          {buckets.map((b) => (
            <Pressable key={b.date} testID={`${testID}-day-${b.date}`} accessibilityRole="button" accessibilityLabel={`Xem lưu lượng API ngày ${formatDateVi(b.date)}`} onPress={() => setSelectedDate(b.date)} style={{ flex: 1, height: "100%" }} />
          ))}
        </View>
      </View>

      <View style={[styles.legendRow, { gap: spacing[3] }]}>
        {[
          { key: "fresh", label: "Lượt xử lý trực tiếp", color: colors.brand.accentInk },
          { key: "cache", label: "ETag 304 Cache Hit", color: colors.risk.low },
        ].map((item) => (
          <View key={item.key} style={[styles.legendItem, { gap: spacing[1] }]}>
            <View style={[styles.swatch, { backgroundColor: item.color, borderRadius: radius.sm }]} />
            <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>{item.label}</Text>
          </View>
        ))}
      </View>
    </View>
  );
}

/** 3. HITL False-Positive Rate by ICB Sector Horizontal Bar Chart SVG. */
export function HitlFpRateBarSvg({
  items,
  overallRate,
  testID = "s25-hitl-fp-chart",
}: {
  readonly items: HitlSummaryResponse["items"];
  readonly overallRate?: number | null;
  readonly testID?: string;
}): React.ReactElement {
  const { colors, spacing, typography } = useTheme();
  const [chartWidth, onLayout] = useMeasuredWidth();

  const sectors = useMemo(() => {
    const agg = new Map<string, { code: string; total: number; benign: number }>();
    for (const cell of items) {
      const code = cell.icb_code_level2 || "Khác";
      const prev = agg.get(code) ?? { code, total: 0, benign: 0 };
      prev.total += Math.max(0, cell.total_count);
      prev.benign += Math.max(0, cell.benign_exception_count);
      agg.set(code, prev);
    }
    return Array.from(agg.values())
      .map((s) => ({
        ...s,
        label: ICB_SECTOR_NAMES_VI[s.code] ? `${ICB_SECTOR_NAMES_VI[s.code]} (${s.code})` : `ICB ${s.code}`,
        fpRate: s.total > 0 ? s.benign / s.total : 0,
      }))
      .sort((a, b) => b.fpRate - a.fpRate)
      .slice(0, 8);
  }, [items]);

  if (sectors.length === 0) {
    return (
      <Text testID={`${testID}-empty`} style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>
        Chưa có đủ phản hồi để lập biểu đồ tỷ lệ ngoại lệ theo ngành ICB.
      </Text>
    );
  }

  const maxFp = Math.min(1, Math.max(0.4, overallRate ?? 0, ...sectors.map((s) => s.fpRate)) * 1.15);
  const rowH = 34;
  const topPad = 12;
  const svgH = topPad + sectors.length * rowH + 8;
  const trackW = Math.max(80, chartWidth - 8);
  const toX = (rate: number) => 4 + (Math.min(maxFp, Math.max(0, rate)) / maxFp) * trackW;

  return (
    <View testID={testID} style={{ gap: spacing[1] }}>
      <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }}>
        Tỷ lệ ngoại lệ ngành (False-Positive) theo nhóm ICB
      </Text>
      <View onLayout={onLayout} accessible accessibilityRole="image" accessibilityLabel="Biểu đồ tỷ lệ ngoại lệ ngành theo mã ICB cấp 2" style={styles.chartWrap}>
        <Svg width={chartWidth} height={svgH} viewBox={`0 0 ${chartWidth} ${svgH}`}>
          {typeof overallRate === "number" && Number.isFinite(overallRate) ? (
            <Line x1={toX(overallRate)} y1={topPad - 4} x2={toX(overallRate)} y2={svgH - 4} stroke={colors.brand.accentInk} strokeWidth={1.2} strokeDasharray="3 3" />
          ) : null}
          {sectors.map((sec, idx) => {
            const y = topPad + idx * rowH;
            const barW = Math.max(2, toX(sec.fpRate) - 4);
            const barColor = sec.fpRate >= 0.3 ? colors.risk.high : sec.fpRate >= 0.15 ? colors.risk.mid : colors.risk.low;
            return (
              <React.Fragment key={sec.code}>
                <SvgText x={4} y={y + 11} fill={colors.ink.primary} fontSize={10.5} fontWeight="600">{sec.label}</SvgText>
                <SvgText x={chartWidth - 4} y={y + 11} fill={barColor} fontSize={10} fontWeight="700" textAnchor="end">
                  {`${formatPercentVi(sec.fpRate, { decimals: 1 })} (${formatIntegerVi(sec.benign)}/${formatIntegerVi(sec.total)})`}
                </SvgText>
                <Rect x={4} y={y + 16} width={trackW} height={9} rx={3} fill={colors.surface.surfaceMuted} />
                <Rect x={4} y={y + 16} width={barW} height={9} rx={3} fill={barColor} />
              </React.Fragment>
            );
          })}
        </Svg>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  chartWrap: { width: "100%", overflow: "hidden", position: "relative" },
  dupontRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  borderedBox: { borderWidth: 1, borderCurve: "continuous" },
  hitRow: { position: "absolute", top: 0, flexDirection: "row" },
  legendRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  legendItem: { flexDirection: "row", alignItems: "center" },
  swatch: { width: 10, height: 10 },
});
