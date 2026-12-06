import React from "react";
import { StyleSheet, Text, View } from "react-native";

import type { LineageComponentItem } from "@/api/queries/company";
import {
  PUBLISHED_AT_BASIS_LABELS_VI,
  formatDerivationMethodLabelVi,
  formatSourceProviderLabelVi,
  formatTaxonomyLabelVi,
  getStatementMetricLabelVi,
  sanitizeFilingReference,
  type ComplianceTone,
} from "@/compliance/ratio-lineage-catalog";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatPeriodLabelVi,
  formatStatementMetricValueVi,
} from "@/utils/format-vn";

function resolveToneColors(
  tone: ComplianceTone,
  colors: ReturnType<typeof useTheme>["colors"],
): { readonly bg: string; readonly fg: string } {
  switch (tone) {
    case "low":
      return { bg: colors.risk.lowSoft, fg: colors.risk.low };
    case "mid":
      return { bg: colors.risk.midSoft, fg: colors.risk.mid };
    case "high":
      return { bg: colors.risk.highSoft, fg: colors.risk.high };
    case "neutral":
    default:
      return { bg: colors.surface.surfaceMuted, fg: colors.risk.neutralFlag };
  }
}

export function SourceStatusPill({
  label,
  tone,
}: {
  readonly label: string;
  readonly tone: ComplianceTone;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const toneColors = resolveToneColors(tone, colors);

  return (
    <View
      style={[
        styles.statusPill,
        {
          backgroundColor: toneColors.bg,
          borderRadius: radius.sm,
          paddingHorizontal: spacing[2],
          paddingVertical: spacing[1],
        },
      ]}
    >
      <Text
        style={{
          color: toneColors.fg,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.caption.fontSize,
          lineHeight: typography.scale.caption.lineHeight,
          fontWeight: "600",
        }}
      >
        {label}
      </Text>
    </View>
  );
}

export function SourceMetadataRow({
  label,
  value,
  mono = false,
  truncateMiddle = false,
}: {
  readonly label: string;
  readonly value: string;
  readonly mono?: boolean;
  readonly truncateMiddle?: boolean;
}): React.ReactElement {
  const { colors, spacing, typography } = useTheme();
  const bodyMaxScale = typography.numericRules.dynamicType.bodyMaxScale;

  return (
    <View style={[styles.metaRow, { gap: spacing[2] }]}>
      <Text
        maxFontSizeMultiplier={bodyMaxScale}
        style={{
          color: colors.ink.muted,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.caption.fontSize,
          lineHeight: typography.scale.caption.lineHeight,
          flexShrink: 0,
        }}
      >
        {label}
      </Text>
      <Text
        selectable
        numberOfLines={truncateMiddle ? 1 : undefined}
        ellipsizeMode={truncateMiddle ? "middle" : undefined}
        maxFontSizeMultiplier={bodyMaxScale}
        style={[
          mono ? TABULAR_NUMS_STYLE : undefined,
          {
            color: colors.ink.primary,
            fontFamily: mono
              ? typography.fontFamily.monoPrimary
              : typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
            fontWeight: "500",
            textAlign: "right",
            flex: 1,
            flexShrink: 1,
            minWidth: 0,
          },
        ]}
      >
        {value}
      </Text>
    </View>
  );
}

export function LineageComponentCard({
  item,
}: {
  readonly item: LineageComponentItem;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const formattedValue = formatStatementMetricValueVi(item.metric_id, item.value);
  const metricLabel = getStatementMetricLabelVi(item.metric_id);
  const periodLabel = formatPeriodLabelVi(item.period_end_date, item.period_type);
  const derivationLabel = formatDerivationMethodLabelVi(item.derivation_method);
  const providerLabel = formatSourceProviderLabelVi(item.source_provider);
  const basisLabel = item.published_at_basis
    ? (PUBLISHED_AT_BASIS_LABELS_VI[item.published_at_basis] ?? "Theo hồ sơ công bố")
    : null;
  const filingRef = sanitizeFilingReference(item.filing_id, periodLabel);

  return (
    <View
      style={[
        styles.componentCard,
        {
          backgroundColor: colors.surface.surfaceMuted,
          borderColor: colors.border.default,
          borderRadius: radius.md,
          padding: spacing["2_5"],
          gap: spacing["1_5"],
        },
      ]}
    >
      <View style={[styles.componentHeader, { gap: spacing[2] }]}>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.bodyCompact.fontSize,
            lineHeight: typography.scale.bodyCompact.lineHeight,
            fontWeight: "600",
            flex: 1,
          }}
        >
          {metricLabel}
        </Text>
        <Text
          selectable
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.monoCell.fontSize,
              lineHeight: typography.scale.monoCell.lineHeight,
              fontWeight: "700",
            },
          ]}
        >
          {formattedValue}
        </Text>
      </View>

      <View style={{ gap: 4 }}>
        <SourceMetadataRow
          label="Kỳ & Chuẩn mực"
          value={`${periodLabel} · ${formatTaxonomyLabelVi(item.taxonomy_version)}`}
        />
        <SourceMetadataRow label="Phương thức" value={derivationLabel} />
        <SourceMetadataRow label="Nguồn cung cấp" value={providerLabel} />
        {item.published_at ? (
          <SourceMetadataRow label="Ngày công bố" value={formatDateVi(item.published_at)} mono />
        ) : null}
        {item.effective_available_at ? (
          <SourceMetadataRow
            label="Hiệu lực dữ liệu"
            value={formatDateVi(item.effective_available_at)}
            mono
          />
        ) : null}
        {basisLabel ? <SourceMetadataRow label="Căn cứ ngày" value={basisLabel} /> : null}
        <SourceMetadataRow label="Hồ sơ nguồn" value={filingRef} mono />
        {item.canonical_content_sha256 ? (
          <SourceMetadataRow
            label="SHA-256"
            value={item.canonical_content_sha256}
            mono
            truncateMiddle
          />
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  statusPill: { borderCurve: "continuous", alignSelf: "flex-start" },
  componentCard: { borderWidth: 1, borderCurve: "continuous" },
  componentHeader: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
  },
  metaRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
  },
});
