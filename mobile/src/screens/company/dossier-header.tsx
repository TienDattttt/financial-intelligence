import React from "react";
import { StyleSheet, Text, View } from "react-native";

import { formatTaxonomyLabelVi } from "@/compliance/ratio-lineage-catalog";
import {
  Button,
  RiskTierBadge,
  ScrollablePillTabs,
  ShieldLockIcon,
  SkeletonShimmer,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";

export function DossierLoadingSkeleton({ gutter }: { readonly gutter: number }): React.ReactElement {
  const { spacing } = useTheme();
  return (
    <View
      testID="s08-loading-skeleton"
      style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[3] }}
    >
      <SkeletonShimmer height={76} />
      <View style={[styles.kpiRow, { gap: spacing[2] }]}>
        <SkeletonShimmer height={94} style={styles.flexOne} />
        <SkeletonShimmer height={94} style={styles.flexOne} />
      </View>
      <View style={[styles.kpiRow, { gap: spacing[2] }]}>
        <SkeletonShimmer height={94} style={styles.flexOne} />
        <SkeletonShimmer height={94} style={styles.flexOne} />
      </View>
      <SkeletonShimmer height={140} />
    </View>
  );
}

export function FinancialInstitutionNotice({
  ticker,
  onGoScreener,
  onGoOverview,
}: {
  readonly ticker: string;
  readonly onGoScreener: () => void;
  readonly onGoOverview: () => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  return (
    <View
      testID="s08-financial-institution-notice"
      accessibilityRole="alert"
      style={[
        styles.noticeCard,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.strong,
          borderRadius: radius.lg,
          padding: spacing[4],
          gap: spacing[2],
        },
      ]}
    >
      <View style={[styles.noticeHeader, { gap: spacing[2] }]}>
        <ShieldLockIcon size={20} color={colors.brand.accentInk} />
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            lineHeight: typography.scale.sectionTitle.lineHeight,
            fontWeight: "700",
            flex: 1,
          }}
        >
          {`${ticker} thuộc nhóm định chế tài chính ngoài phạm vi mô hình`}
        </Text>
      </View>
      <Text
        style={{
          color: colors.ink.muted,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.bodyCompact.fontSize,
          lineHeight: typography.scale.bodyCompact.lineHeight,
        }}
      >
        FinIntel chỉ áp dụng bộ chỉ số chuẩn hóa VAS và mô hình cảnh báo rủi ro định lượng cho doanh nghiệp phi tài chính (CORPORATE) trên HOSE, HNX và UPCOM. Ngân hàng, Chứng khoán và Bảo hiểm được loại trừ để tránh sai lệch cấu trúc báo cáo.
      </Text>
      <View style={[styles.noticeActions, { gap: spacing[2] }]}>
        <Button
          testID="s08-excluded-screener-btn"
          title="Sàng lọc DN phi tài chính"
          variant="primary"
          size="sm"
          onPress={onGoScreener}
          style={styles.flexOne}
        />
        <Button
          testID="s08-excluded-overview-btn"
          title="Về Tổng quan"
          variant="secondary"
          size="sm"
          onPress={onGoOverview}
          style={styles.flexOne}
        />
      </View>
    </View>
  );
}

export interface DossierStickyHeaderProps<T extends string> {
  readonly ticker: string;
  readonly companyName: string;
  readonly riskTier?: string | null;
  readonly scopeLabel: string;
  readonly periodLabel: string;
  readonly taxonomyVersion?: string | null;
  readonly gutter: number;
  readonly tabs: readonly TabOption<T>[];
  readonly activeTab: T;
  readonly onSelectTab: (tab: T) => void;
  readonly onPressTearSheet: () => void;
}

export function DossierStickyHeader<T extends string>({
  ticker,
  companyName,
  riskTier,
  scopeLabel,
  periodLabel,
  taxonomyVersion,
  gutter,
  tabs,
  activeTab,
  onSelectTab,
  onPressTearSheet,
}: DossierStickyHeaderProps<T>): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  return (
    <View
      testID="s08-company-header"
      style={[
        styles.stickyHeader,
        {
          backgroundColor: colors.surface.surface,
          borderBottomColor: colors.border.default,
          paddingHorizontal: gutter,
          paddingTop: spacing["2_5"],
          paddingBottom: spacing[2],
          gap: spacing[2],
        },
      ]}
    >
      <View style={[styles.headerTopRow, { gap: spacing[2] }]}>
        <View style={styles.flexOne}>
          <View style={[styles.tickerBadgeRow, { gap: spacing[2] }]}>
            <View
              style={[
                styles.tickerChip,
                {
                  backgroundColor: colors.brand.primary,
                  borderRadius: radius.sm,
                  paddingHorizontal: spacing[2],
                  paddingVertical: 2,
                },
              ]}
            >
              <Text
                selectable
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.brand.primaryForeground,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.label.fontSize,
                    fontWeight: "700",
                  },
                ]}
              >
                {ticker}
              </Text>
            </View>
            <RiskTierBadge testID="s08-risk-tier-badge" tier={riskTier ?? null} compact />
          </View>
          <Text
            numberOfLines={2}
            selectable
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              lineHeight: typography.scale.sectionTitle.lineHeight,
              fontWeight: "700",
              marginTop: 4,
            }}
          >
            {companyName}
          </Text>
        </View>

        <Button
          testID="s08-tear-sheet-btn"
          title="Báo cáo PDF"
          variant="secondary"
          size="sm"
          onPress={onPressTearSheet}
        />
      </View>

      <View style={[styles.metaPillsRow, { gap: spacing["1_5"] }]}>
        <View
          style={[
            styles.metaPill,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderColor: colors.border.default,
              borderRadius: radius.pill,
              paddingHorizontal: spacing[2],
              paddingVertical: 2,
            },
          ]}
        >
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "600",
            }}
          >
            {`${scopeLabel} · ${periodLabel}`}
          </Text>
        </View>
        {taxonomyVersion ? (
          <View
            style={[
              styles.metaPill,
              {
                backgroundColor: colors.surface.surfaceMuted,
                borderColor: colors.border.default,
                borderRadius: radius.pill,
                paddingHorizontal: spacing[2],
                paddingVertical: 2,
              },
            ]}
          >
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              {formatTaxonomyLabelVi(taxonomyVersion)}
            </Text>
          </View>
        ) : null}
      </View>

      <ScrollablePillTabs
        testID="s08-dossier-tabs"
        options={tabs}
        value={activeTab}
        onChange={onSelectTab}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1 },
  kpiRow: { flexDirection: "row", alignItems: "stretch" },
  noticeCard: { borderWidth: 1, borderCurve: "continuous" },
  noticeHeader: { flexDirection: "row", alignItems: "center" },
  noticeActions: { flexDirection: "row", alignItems: "center" },
  stickyHeader: { borderBottomWidth: 1 },
  headerTopRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
  },
  tickerBadgeRow: { flexDirection: "row", alignItems: "center" },
  tickerChip: { borderCurve: "continuous" },
  metaPillsRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  metaPill: { borderWidth: 1 },
});
