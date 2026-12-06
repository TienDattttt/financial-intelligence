import React from "react";
import { Pressable, StyleSheet, Text, View, type StyleProp, type ViewStyle } from "react-native";

import { formatNegativeEquityLabel } from "@/compliance/legal";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatIntegerVi, formatNumberVi, formatPercentVi } from "@/utils/format-vn";
import { AlertTriangleIcon, CheckMarkIcon } from "./icons";
import { RiskTierBadge } from "./risk-tier-badge";

export interface CompanyListCardProps {
  readonly ticker: string;
  readonly companyName?: string | null;
  readonly exchange?: string | null;
  readonly sectorName?: string | null;
  readonly riskTier?: string | null;
  readonly calibratedDistressProb?: number | null;
  readonly altmanZDoublePrime?: number | null;
  readonly beneishM8Score?: number | null;
  readonly piotroskiFScore?: number | null;
  readonly roeTotal?: number | null;
  readonly roeTotalFlag?: string | null;
  readonly redFlagCount?: number;
  readonly criticalRedFlagCount?: number;
  readonly compareSelected?: boolean;
  readonly compareDisabled?: boolean;
  readonly onToggleCompare?: () => void;
  readonly onPress?: () => void;
  readonly rightSlot?: React.ReactNode;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function CompanyListCard({
  ticker,
  companyName,
  exchange,
  sectorName,
  riskTier,
  calibratedDistressProb,
  altmanZDoublePrime,
  beneishM8Score,
  piotroskiFScore,
  roeTotal,
  roeTotalFlag,
  redFlagCount = 0,
  criticalRedFlagCount = 0,
  compareSelected = false,
  compareDisabled = false,
  onToggleCompare,
  onPress,
  rightSlot,
  style,
  testID,
}: CompanyListCardProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const maxCellScale = typography.numericRules.dynamicType.tableCellMaxScale;

  const negEquityLabel = formatNegativeEquityLabel(roeTotalFlag);
  const roeDisplay =
    negEquityLabel ?? (roeTotal !== null && roeTotal !== undefined ? formatPercentVi(roeTotal) : "—");
  const subMeta = [exchange, sectorName].filter((part): part is string => Boolean(part)).join(" · ");

  const fScoreDisplay =
    piotroskiFScore !== null && piotroskiFScore !== undefined && Number.isFinite(piotroskiFScore)
      ? `${formatIntegerVi(piotroskiFScore)}/9`
      : "—";

  const metrics: readonly { readonly label: string; readonly value: string }[] = [
    { label: "1Y PD", value: formatPercentVi(calibratedDistressProb) },
    { label: "Z″", value: formatNumberVi(altmanZDoublePrime, 2) },
    { label: "M-Score", value: formatNumberVi(beneishM8Score, 2) },
    { label: "F-Score", value: fScoreDisplay },
  ];

  const identityContent = (
    <>
      <View style={[styles.tickerRow, { gap: spacing[2] }]}>
        <Text
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.monoKpi.fontSize,
              lineHeight: typography.scale.monoKpi.lineHeight,
              fontWeight: "700",
            },
          ]}
        >
          {ticker.toUpperCase()}
        </Text>
        {subMeta ? (
          <Text
            numberOfLines={1}
            style={{
              color: colors.ink.subtle,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              lineHeight: typography.scale.caption.lineHeight,
              flex: 1,
              flexShrink: 1,
            }}
          >
            {subMeta}
          </Text>
        ) : null}
      </View>
      {companyName ? (
        <Text
          numberOfLines={1}
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.cardTitle.fontSize,
            lineHeight: typography.scale.cardTitle.lineHeight,
            fontWeight: "600",
            marginTop: 2,
          }}
        >
          {companyName}
        </Text>
      ) : null}
    </>
  );

  const metricsAndFooterContent = (
    <>
      <View
        style={[
          styles.metricsStrip,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderRadius: radius.md,
            paddingVertical: spacing[2],
            paddingHorizontal: spacing["2_5"],
            marginTop: spacing["2_5"],
          },
        ]}
      >
        {metrics.map((metric) => (
          <View key={metric.label} style={styles.metricCell}>
            <Text
              numberOfLines={1}
              maxFontSizeMultiplier={maxCellScale}
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                lineHeight: typography.scale.caption.lineHeight,
              }}
            >
              {metric.label}
            </Text>
            <Text
              numberOfLines={1}
              maxFontSizeMultiplier={maxCellScale}
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.monoCell.fontSize,
                  lineHeight: typography.scale.monoCell.lineHeight,
                  fontWeight: "600",
                  marginTop: 2,
                },
              ]}
            >
              {metric.value}
            </Text>
          </View>
        ))}
      </View>

      <View style={[styles.footerRow, { marginTop: spacing[2], gap: spacing[2] }]}>
        <View style={[styles.roeRow, { gap: spacing[1] }]}>
          <Text
            style={{
              color: colors.ink.subtle,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            ROE:
          </Text>
          <Text
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: negEquityLabel ? colors.risk.mid : colors.ink.primary,
                fontFamily: negEquityLabel
                  ? typography.fontFamily.sansPrimary
                  : typography.fontFamily.monoPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              },
            ]}
          >
            {roeDisplay}
          </Text>
        </View>

        {redFlagCount > 0 ? (
          <View style={[styles.flagRow, { gap: 4 }]}>
            <AlertTriangleIcon
              size={13}
              color={criticalRedFlagCount > 0 ? colors.risk.high : colors.risk.mid}
            />
            <Text
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: criticalRedFlagCount > 0 ? colors.risk.high : colors.risk.mid,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                },
              ]}
            >
              {`${formatIntegerVi(redFlagCount)} cờ đỏ`}
            </Text>
          </View>
        ) : null}
      </View>
    </>
  );

  return (
    <View
      testID={testID}
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing.semantic.cardPadding,
        },
        style,
      ]}
    >
      <View style={[styles.topRow, { gap: spacing[2] }]}>
        {onPress ? (
          <Pressable
            testID={testID ? `${testID}-press` : undefined}
            onPress={onPress}
            accessibilityRole="button"
            accessibilityLabel={`Hồ sơ doanh nghiệp ${ticker.toUpperCase()}${companyName ? ` ${companyName}` : ""}`}
            style={({ pressed }) => [
              styles.identityCol,
              styles.identityPressable,
              {
                borderRadius: radius.sm,
                backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
              },
            ]}
          >
            {identityContent}
          </Pressable>
        ) : (
          <View style={styles.identityCol}>{identityContent}</View>
        )}

        <View style={[styles.actionsCol, { gap: spacing[1] }]}>
          <RiskTierBadge tier={riskTier} compact />
          {onToggleCompare ? (
            <Pressable
              testID={testID ? `${testID}-compare` : undefined}
              disabled={compareDisabled && !compareSelected}
              onPress={onToggleCompare}
              hitSlop={{ top: 10, bottom: 10, left: 10, right: 10 }}
              accessibilityRole="checkbox"
              accessibilityLabel={`Chọn so sánh ${ticker.toUpperCase()}`}
              accessibilityState={{
                checked: compareSelected,
                disabled: compareDisabled && !compareSelected,
              }}
              style={[
                styles.compareBtn,
                {
                  backgroundColor: compareSelected
                    ? colors.brand.primary
                    : colors.surface.surfaceMuted,
                  borderColor: compareSelected
                    ? colors.brand.primary
                    : colors.border.strong,
                  borderRadius: radius.sm,
                  opacity: compareDisabled && !compareSelected ? 0.45 : 1,
                },
              ]}
            >
              {compareSelected ? (
                <CheckMarkIcon size={13} color={colors.brand.primaryForeground} />
              ) : null}
            </Pressable>
          ) : null}
          {rightSlot}
        </View>
      </View>

      {onPress ? (
        <Pressable
          accessible={false}
          accessibilityRole="button"
          accessibilityLabel={`Mở hồ sơ doanh nghiệp ${ticker.toUpperCase()}`}
          onPress={onPress}
          style={({ pressed }) => ({ opacity: pressed ? 0.85 : 1 })}
        >
          {metricsAndFooterContent}
        </Pressable>
      ) : (
        metricsAndFooterContent
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  topRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
  },
  identityCol: {
    flex: 1,
    flexShrink: 1,
    minWidth: 0,
  },
  identityPressable: {
    minHeight: 44,
    justifyContent: "center",
    borderCurve: "continuous",
  },
  tickerRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  actionsCol: {
    flexDirection: "row",
    alignItems: "center",
    flexShrink: 0,
  },
  compareBtn: {
    width: 24,
    height: 24,
    borderWidth: 1.5,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
  metricsStrip: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderCurve: "continuous",
  },
  metricCell: {
    flex: 1,
    minWidth: 0,
  },
  footerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  roeRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  flagRow: {
    flexDirection: "row",
    alignItems: "center",
  },
});
