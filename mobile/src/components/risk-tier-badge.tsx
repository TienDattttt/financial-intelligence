import React from "react";
import { StyleSheet, Text, View, type StyleProp, type ViewStyle } from "react-native";

import { RISK_TIER_LEGAL_LABEL_VI } from "@/compliance/legal";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";

export type RiskTierCode = "R1" | "R2" | "R3" | "R4" | "R5";
export type RiskTone = "low" | "mid" | "high" | "neutral";

interface RiskTierMeta {
  readonly code: string;
  readonly label: string;
  readonly shortLabel: string;
  readonly tone: RiskTone;
}

const RISK_TIER_DISPLAY: Record<RiskTierCode, RiskTierMeta> = {
  R1: { code: "R1", label: "Rủi ro rất thấp", shortLabel: "Rất thấp", tone: "low" },
  R2: { code: "R2", label: "Rủi ro thấp", shortLabel: "Thấp", tone: "low" },
  R3: { code: "R3", label: "Rủi ro trung bình", shortLabel: "Trung bình", tone: "mid" },
  R4: { code: "R4", label: "Rủi ro cao", shortLabel: "Cao", tone: "high" },
  R5: { code: "R5", label: "Rủi ro rất cao", shortLabel: "Rất cao", tone: "high" },
};

const UNKNOWN_TIER_META: RiskTierMeta = {
  code: "—",
  label: "Chưa phân nhóm",
  shortLabel: "Chưa phân nhóm",
  tone: "neutral",
};

export function resolveRiskTierMeta(tier: string | null | undefined): RiskTierMeta {
  const normalized = typeof tier === "string" ? tier.trim().toUpperCase() : "";
  if (
    normalized === "R1" ||
    normalized === "R2" ||
    normalized === "R3" ||
    normalized === "R4" ||
    normalized === "R5"
  ) {
    return RISK_TIER_DISPLAY[normalized];
  }
  return UNKNOWN_TIER_META;
}

export interface RiskTierBadgeProps {
  readonly tier: string | null | undefined;
  readonly compact?: boolean;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function RiskTierBadge({
  tier,
  compact = false,
  style,
  testID,
}: RiskTierBadgeProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const meta = resolveRiskTierMeta(tier);

  const bg =
    meta.tone === "low"
      ? colors.risk.lowSoft
      : meta.tone === "mid"
        ? colors.risk.midSoft
        : meta.tone === "high"
          ? colors.risk.highSoft
          : colors.surface.surfaceMuted;

  const fg =
    meta.tone === "low"
      ? colors.risk.low
      : meta.tone === "mid"
        ? colors.risk.mid
        : meta.tone === "high"
          ? colors.risk.high
          : colors.risk.neutralFlag;

  const labelText = compact ? meta.shortLabel : meta.label;

  return (
    <View
      testID={testID}
      accessibilityRole="text"
      accessibilityLabel={`${RISK_TIER_LEGAL_LABEL_VI}: ${meta.code} ${meta.label}`}
      style={[
        styles.badge,
        {
          backgroundColor: bg,
          borderRadius: radius.sm,
          paddingHorizontal: spacing[2],
          paddingVertical: spacing[1],
          gap: spacing["1_5"],
        },
        style,
      ]}
    >
      <Text
        style={[
          TABULAR_NUMS_STYLE,
          {
            color: fg,
            fontFamily: typography.fontFamily.monoPrimary,
            fontSize: typography.scale.monoBadge.fontSize,
            lineHeight: typography.scale.monoBadge.lineHeight,
            fontWeight: "700",
          },
        ]}
      >
        {meta.code}
      </Text>
      <Text
        numberOfLines={1}
        style={{
          color: fg,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.caption.fontSize,
          lineHeight: typography.scale.caption.lineHeight,
          fontWeight: "600",
          flexShrink: 1,
        }}
      >
        {labelText}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  badge: {
    flexDirection: "row",
    alignItems: "center",
    alignSelf: "flex-start",
    borderCurve: "continuous",
  },
});
