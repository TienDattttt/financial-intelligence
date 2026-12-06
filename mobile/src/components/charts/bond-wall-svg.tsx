import React, { useMemo, useState } from "react";
import { StyleSheet, Text, View, type LayoutChangeEvent } from "react-native";
import Svg, { Line, Rect } from "react-native-svg";

import type { CompanyBondSignalsResponse } from "@/api/queries/company";
import { formatSourceProviderLabelVi } from "@/compliance/ratio-lineage-catalog";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatMultipleVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";

export interface BondWallSvgProps {
  readonly bondSignals?: CompanyBondSignalsResponse | null;
  readonly testID?: string;
}

type PressureTone = "low" | "mid" | "high" | "neutral";

const PRESSURE_META_VI: Record<
  CompanyBondSignalsResponse["liquidity_pressure_status"],
  { readonly label: string; readonly tone: PressureTone }
> = {
  NO_BONDS: { label: "Không có dư nợ trái phiếu", tone: "neutral" },
  COVERED: { label: "Tiền mặt bao phủ đáo hạn 12T", tone: "low" },
  WATCH: { label: "Cần theo dõi dòng tiền đáo hạn", tone: "mid" },
  HIGH_PRESSURE: { label: "Áp lực thanh khoản cao", tone: "high" },
  PAYMENT_DELAY: { label: "Ghi nhận chậm thanh toán", tone: "high" },
  MISSING_CASH_DATA: { label: "Thiếu dữ liệu tiền mặt đối chiếu", tone: "neutral" },
};

const CHART_HEIGHT = 128;
const CHART_TOP_PAD = 12;
const CHART_BOTTOM_PAD = 12;
const FALLBACK_WIDTH = 310;

interface BondBarItem {
  readonly key: string;
  readonly label: string;
  readonly value: number;
  readonly formatted: string;
  readonly color: string;
}

export function BondWallSvg({
  bondSignals,
  testID = "s08-bond-wall",
}: BondWallSvgProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [canvasWidth, setCanvasWidth] = useState<number>(FALLBACK_WIDTH);

  const handleLayout = (event: LayoutChangeEvent) => {
    const nextW = Math.floor(event.nativeEvent.layout.width);
    if (nextW > 0 && Math.abs(nextW - canvasWidth) >= 2) {
      setCanvasWidth(nextW);
    }
  };

  const pressureMeta = bondSignals
    ? PRESSURE_META_VI[bondSignals.liquidity_pressure_status] ?? PRESSURE_META_VI.NO_BONDS
    : PRESSURE_META_VI.NO_BONDS;

  const badgeColors = useMemo(() => {
    switch (pressureMeta.tone) {
      case "low":
        return { bg: colors.risk.lowSoft, fg: colors.risk.low };
      case "mid":
        return { bg: colors.risk.midSoft, fg: colors.risk.mid };
      case "high":
        return { bg: colors.risk.highSoft, fg: colors.risk.high };
      case "neutral":
      default:
        return { bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
    }
  }, [colors, pressureMeta.tone]);

  const outstanding = Math.max(0, bondSignals?.outstanding_bond_vnd ?? 0);
  const maturity12m = Math.max(0, bondSignals?.bond_maturity_12m_vnd ?? 0);
  const beyond12m = Math.max(0, outstanding - maturity12m);
  const cashAndSt = Math.max(0, bondSignals?.total_cash_and_st_investments_vnd ?? 0);
  const hasDebt = Boolean(bondSignals?.has_outstanding_bonds && outstanding > 0);

  const bars = useMemo<readonly BondBarItem[]>(() => {
    if (!hasDebt) return [];
    const maturityColor =
      pressureMeta.tone === "high"
        ? colors.risk.high
        : pressureMeta.tone === "mid"
          ? colors.risk.mid
          : colors.brand.accentInk;

    return [
      {
        key: "maturity_12m",
        label: "Đáo hạn 12T",
        value: maturity12m,
        formatted: formatVndBillionsVi(maturity12m, { zeroAsZero: true, withUnit: true }),
        color: maturityColor,
      },
      {
        key: "beyond_12m",
        label: "Sau 12T",
        value: beyond12m,
        formatted: formatVndBillionsVi(beyond12m, { zeroAsZero: true, withUnit: true }),
        color: colors.brand.primary,
      },
      {
        key: "total_bonds",
        label: "Tổng dư nợ TP",
        value: outstanding,
        formatted: formatVndBillionsVi(outstanding, { zeroAsZero: true, withUnit: true }),
        color: colors.quintile.q3,
      },
      {
        key: "cash_buffer",
        label: "Tiền & ĐT NH",
        value: cashAndSt,
        formatted: formatVndBillionsVi(cashAndSt, { zeroAsZero: true, withUnit: true }),
        color: colors.risk.low,
      },
    ];
  }, [
    beyond12m,
    cashAndSt,
    colors.brand.accentInk,
    colors.brand.primary,
    colors.quintile.q3,
    colors.risk.high,
    colors.risk.low,
    colors.risk.mid,
    hasDebt,
    maturity12m,
    outstanding,
    pressureMeta.tone,
  ]);

  const maxBarValue = useMemo(() => {
    const rawMax = bars.reduce((acc, item) => Math.max(acc, item.value), 0);
    return rawMax > 0 ? rawMax : 1;
  }, [bars]);

  const usableHeight = CHART_HEIGHT - CHART_TOP_PAD - CHART_BOTTOM_PAD;
  const barSlotWidth = bars.length > 0 ? canvasWidth / bars.length : canvasWidth;
  const barWidth = Math.max(20, Math.min(44, Math.floor(barSlotWidth * 0.54)));

  const cashLineY = useMemo(() => {
    if (!hasDebt || cashAndSt <= 0 || maxBarValue <= 0) return null;
    const ratio = Math.min(1, Math.max(0, cashAndSt / maxBarValue));
    return Number((CHART_TOP_PAD + usableHeight * (1 - ratio)).toFixed(2));
  }, [cashAndSt, hasDebt, maxBarValue, usableHeight]);

  const a11ySummary = hasDebt
    ? `Biểu đồ tường đáo hạn trái phiếu doanh nghiệp: Tổng dư nợ ${formatVndBillionsVi(outstanding, { withUnit: true })}, đáo hạn 12 tháng ${formatVndBillionsVi(maturity12m, { zeroAsZero: true, withUnit: true })}, tiền và đầu tư ngắn hạn ${formatVndBillionsVi(cashAndSt, { zeroAsZero: true, withUnit: true })}. Trạng thái: ${pressureMeta.label}.`
    : "Không ghi nhận dư nợ trái phiếu doanh nghiệp lưu hành.";

  return (
    <View
      testID={testID}
      accessible
      accessibilityRole="summary"
      accessibilityLabel={a11ySummary}
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing.semantic.cardPadding,
          gap: spacing[2],
        },
      ]}
    >
      <View style={[styles.headerRow, { gap: spacing[2] }]}>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            lineHeight: typography.scale.sectionTitle.lineHeight,
            fontWeight: "600",
            flex: 1,
          }}
        >
          Tường đáo hạn trái phiếu
        </Text>
        <View
          style={[
            styles.statusPill,
            {
              backgroundColor: badgeColors.bg,
              borderRadius: radius.sm,
              paddingHorizontal: spacing[2],
              paddingVertical: 3,
            },
          ]}
        >
          <Text
            style={{
              color: badgeColors.fg,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "600",
            }}
          >
            {pressureMeta.label}
          </Text>
        </View>
      </View>

      {bondSignals?.bond_payment_delay_flag ? (
        <View
          testID={`${testID}-delay-alert`}
          style={[
            styles.delayBanner,
            {
              backgroundColor: colors.risk.highSoft,
              borderColor: colors.risk.high,
              borderRadius: radius.md,
              padding: spacing[2],
            },
          ]}
        >
          <Text
            style={{
              color: colors.risk.high,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "600",
            }}
          >
            Cảnh báo: Ghi nhận sự kiện chậm thanh toán gốc hoặc lãi trái phiếu doanh nghiệp.
          </Text>
        </View>
      ) : null}

      {!hasDebt ? (
        <View
          testID={`${testID}-empty`}
          style={[
            styles.emptyBox,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderColor: colors.border.default,
              borderRadius: radius.md,
              padding: spacing[3],
              gap: spacing[1],
            },
          ]}
        >
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              fontWeight: "600",
            }}
          >
            {bondSignals?.has_bond_data
              ? "Không ghi nhận dư nợ trái phiếu doanh nghiệp lưu hành."
              : "Chưa có dữ liệu trái phiếu doanh nghiệp cho kỳ báo cáo."}
          </Text>
          {cashAndSt > 0 ? (
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {`Tiền & đầu tư ngắn hạn hiện có: ${formatVndBillionsVi(cashAndSt, { withUnit: true })}`}
            </Text>
          ) : null}
        </View>
      ) : (
        <>
          <View onLayout={handleLayout} style={styles.chartArea}>
            <Svg
              testID={`${testID}-svg`}
              width={canvasWidth}
              height={CHART_HEIGHT}
              viewBox={`0 0 ${canvasWidth} ${CHART_HEIGHT}`}
            >
              {[0.25, 0.5, 0.75, 1].map((step) => {
                const y = Number((CHART_TOP_PAD + usableHeight * (1 - step)).toFixed(2));
                return (
                  <Line
                    key={step}
                    x1={0}
                    y1={y}
                    x2={canvasWidth}
                    y2={y}
                    stroke={colors.border.chartSplitLine}
                    strokeWidth={1}
                    strokeDasharray="3 3"
                  />
                );
              })}

              <Line
                x1={0}
                y1={CHART_HEIGHT - CHART_BOTTOM_PAD}
                x2={canvasWidth}
                y2={CHART_HEIGHT - CHART_BOTTOM_PAD}
                stroke={colors.border.strong}
                strokeWidth={1}
              />

              {cashLineY !== null ? (
                <Line
                  x1={0}
                  y1={cashLineY}
                  x2={canvasWidth}
                  y2={cashLineY}
                  stroke={colors.risk.low}
                  strokeWidth={1.25}
                  strokeDasharray="5 3"
                />
              ) : null}

              {bars.map((bar, idx) => {
                const ratio = Math.min(1, Math.max(0, bar.value / maxBarValue));
                const rawBarHeight = ratio * usableHeight;
                const barHeight =
                  bar.value > 0 ? Math.max(4, Number(rawBarHeight.toFixed(2))) : 0;
                const x = Number(
                  (idx * barSlotWidth + (barSlotWidth - barWidth) / 2).toFixed(2),
                );
                const y = Number(
                  (CHART_HEIGHT - CHART_BOTTOM_PAD - barHeight).toFixed(2),
                );
                return (
                  <Rect
                    key={bar.key}
                    testID={`${testID}-bar-${bar.key}`}
                    x={x}
                    y={y}
                    width={barWidth}
                    height={barHeight}
                    rx={radius.sm}
                    ry={radius.sm}
                    fill={bar.color}
                  />
                );
              })}
            </Svg>
          </View>

          <View style={[styles.valuesGrid, { gap: spacing[2] }]}>
            {bars.map((bar) => (
              <View key={bar.key} style={styles.valueCol}>
                <View style={[styles.legendLabelRow, { gap: 4 }]}>
                  <View
                    style={[
                      styles.legendDot,
                      { backgroundColor: bar.color, borderRadius: radius.sm },
                    ]}
                  />
                  <Text
                    numberOfLines={1}
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                    }}
                  >
                    {bar.label}
                  </Text>
                </View>
                <Text
                  selectable
                  numberOfLines={1}
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "700",
                    },
                  ]}
                >
                  {bar.formatted}
                </Text>
              </View>
            ))}
          </View>

          <View style={[styles.footerRow, { gap: spacing[2] }]}>
            {bondSignals?.bond_maturity_to_cash_ratio !== null &&
            bondSignals?.bond_maturity_to_cash_ratio !== undefined ? (
              <Text
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                  },
                ]}
              >
                {`Đáo hạn 12T / Tiền mặt: ${formatMultipleVi(bondSignals.bond_maturity_to_cash_ratio, 2)}`}
              </Text>
            ) : null}
            <Text
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {`${formatSourceProviderLabelVi(bondSignals?.source_provider)}${bondSignals?.as_of_date ? ` · ${formatDateVi(bondSignals.as_of_date)}` : ""}`}
            </Text>
          </View>
        </>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  headerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
  },
  statusPill: {
    borderCurve: "continuous",
  },
  delayBanner: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  emptyBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  chartArea: {
    width: "100%",
    overflow: "hidden",
  },
  valuesGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "space-between",
  },
  valueCol: {
    minWidth: "46%",
    gap: 2,
  },
  legendLabelRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  legendDot: {
    width: 8,
    height: 8,
  },
  footerRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "space-between",
    alignItems: "center",
  },
});
