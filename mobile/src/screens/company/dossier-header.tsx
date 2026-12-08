import React from "react";
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from "react-native";
import Svg, { Path } from "react-native-svg";

import { formatTaxonomyLabelVi } from "@/compliance/ratio-lineage-catalog";
import {
  Button,
  FileCheckIcon,
  RiskTierBadge,
  ScrollablePillTabs,
  ShieldLockIcon,
  SkeletonShimmer,
  WatchlistIcon,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";

function CompareArrowsIcon({ size = 18, color }: { readonly size?: number; readonly color: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M7 16V4m0 0L3.5 7.5M7 4l3.5 3.5M17 8v12m0 0l3.5-3.5M17 20l-3.5-3.5"
        stroke={color}
        strokeWidth={1.8}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

export function DossierLoadingSkeleton({ gutter }: { readonly gutter: number }): React.ReactElement {
  const { spacing } = useTheme();
  return (
    <View
      testID="s08-loading-skeleton"
      style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[3] }}
    >
      <SkeletonShimmer height={76} />
      <SkeletonShimmer height={210} />
      <View style={[styles.kpiRow, { gap: spacing[2] }]}>
        <SkeletonShimmer height={88} style={styles.flexOne} />
        <SkeletonShimmer height={88} style={styles.flexOne} />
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
        FinIntel chỉ áp dụng bộ chỉ số chuẩn hóa VAS và mô hình cảnh báo rủi ro định lượng cho doanh nghiệp phi tài chính trên HOSE, HNX và UPCOM. Ngân hàng, Chứng khoán và Bảo hiểm được loại trừ để tránh sai lệch cấu trúc báo cáo.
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
  readonly exchange?: string | null;
  readonly sectorLabel?: string | null;
  readonly riskTier?: string | null;
  readonly scopeLabel: string;
  readonly periodLabel: string;
  readonly taxonomyVersion?: string | null;
  readonly gutter: number;
  readonly tabs: readonly TabOption<T>[];
  readonly activeTab: T;
  readonly onSelectTab: (tab: T) => void;
  readonly onPressTearSheet: () => void;
  readonly onPressCompare?: () => void;
  readonly onPressForensicAgent?: () => void;
  readonly isWatchlisted?: boolean;
  readonly isWatchlistBusy?: boolean;
  readonly onToggleWatchlist?: () => void;
}

export function DossierStickyHeader<T extends string>({
  ticker,
  companyName,
  exchange,
  sectorLabel,
  riskTier,
  scopeLabel,
  periodLabel,
  taxonomyVersion,
  gutter,
  tabs,
  activeTab,
  onSelectTab,
  onPressTearSheet,
  onPressCompare,
  onPressForensicAgent,
  isWatchlisted = false,
  isWatchlistBusy = false,
  onToggleWatchlist,
}: DossierStickyHeaderProps<T>): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const cleanExchange = exchange?.trim().toUpperCase() || null;

  return (
    <View
      testID="s08-company-header"
      style={[
        styles.stickyHeader,
        {
          backgroundColor: colors.surface.surface,
          borderBottomColor: colors.border.default,
          paddingHorizontal: gutter,
          paddingTop: spacing[2],
          paddingBottom: spacing["1_5"],
          gap: spacing["1_5"],
        },
      ]}
    >
      <View style={[styles.headerTopRow, { gap: spacing[2] }]}>
        <View style={styles.flexOne}>
          <View style={[styles.tickerBadgeRow, { gap: spacing["1_5"] }]}>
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
            {cleanExchange ? (
              <View
                testID="s08-exchange-badge"
                style={[
                  styles.exchangeChip,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.sm,
                    paddingHorizontal: spacing["1_5"],
                    paddingVertical: 2,
                  },
                ]}
              >
                <Text
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "700",
                    },
                  ]}
                >
                  {cleanExchange}
                </Text>
              </View>
            ) : null}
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
          {sectorLabel ? (
            <Text
              testID="s08-icb-sector"
              numberOfLines={1}
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                lineHeight: typography.scale.caption.lineHeight,
                marginTop: 1,
              }}
            >
              {sectorLabel}
            </Text>
          ) : null}
        </View>

        <View style={[styles.headerActions, { gap: spacing[1] }]}>
          {onToggleWatchlist ? (
            <Pressable
              testID="s08-watchlist-toggle-btn"
              onPress={onToggleWatchlist}
              disabled={isWatchlistBusy}
              accessibilityRole="button"
              accessibilityLabel={
                isWatchlisted
                  ? `Bỏ theo dõi ${ticker}`
                  : `Thêm ${ticker} vào danh sách theo dõi`
              }
              accessibilityState={{
                selected: isWatchlisted,
                busy: isWatchlistBusy,
                disabled: isWatchlistBusy,
              }}
              style={({ pressed }) => [
                styles.actionIconBtn,
                {
                  backgroundColor: isWatchlisted
                    ? colors.brand.accentSoft
                    : pressed
                      ? colors.surface.surfaceHover
                      : colors.surface.surfaceMuted,
                  borderColor: isWatchlisted
                    ? colors.brand.accentInk
                    : colors.border.default,
                  borderRadius: radius.md,
                  opacity: isWatchlistBusy ? 0.7 : 1,
                },
              ]}
            >
              {isWatchlistBusy ? (
                <ActivityIndicator
                  size="small"
                  color={isWatchlisted ? colors.brand.accentInk : colors.ink.primary}
                />
              ) : (
                <WatchlistIcon
                  size={18}
                  color={isWatchlisted ? colors.brand.accentInk : colors.ink.primary}
                  strokeWidth={isWatchlisted ? 2.2 : 1.8}
                />
              )}
            </Pressable>
          ) : null}

          {onPressCompare ? (
            <Pressable
              testID="s08-compare-btn"
              onPress={onPressCompare}
              accessibilityRole="button"
              accessibilityLabel={`So sánh ${ticker} với doanh nghiệp cùng ngành`}
              style={({ pressed }) => [
                styles.actionIconBtn,
                {
                  backgroundColor: pressed
                    ? colors.surface.surfaceHover
                    : colors.surface.surfaceMuted,
                  borderColor: colors.border.default,
                  borderRadius: radius.md,
                },
              ]}
            >
              <CompareArrowsIcon size={18} color={colors.ink.primary} />
            </Pressable>
          ) : null}

          {onPressForensicAgent ? (
            <Pressable
              testID="s08-forensic-agent-btn"
              onPress={onPressForensicAgent}
              accessibilityRole="button"
              accessibilityLabel={`Điều tra cảnh báo sớm AI cho ${ticker}`}
              style={({ pressed }) => [
                styles.actionIconBtn,
                {
                  backgroundColor: pressed ? colors.brand.primaryHover : colors.brand.primary,
                  borderColor: colors.brand.primary,
                  borderRadius: radius.md,
                  opacity: pressed ? 0.9 : 1,
                },
              ]}
            >
              <Text style={{ color: colors.brand.primaryForeground, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }}>
                AI
              </Text>
            </Pressable>
          ) : null}

          <Pressable
            testID="s08-tear-sheet-btn"
            onPress={onPressTearSheet}
            accessibilityRole="button"
            accessibilityLabel={`Xuất báo cáo PDF Tear-Sheet cho ${ticker}`}
            style={({ pressed }) => [
              styles.actionIconBtn,
              {
                backgroundColor: pressed
                  ? colors.surface.surfaceHover
                  : colors.brand.accentSoft,
                borderColor: colors.brand.accentInk,
                borderRadius: radius.md,
              },
            ]}
          >
            <FileCheckIcon size={18} color={colors.brand.accentInk} />
          </Pressable>
        </View>
      </View>

      <View style={[styles.metaPillsRow, { gap: spacing["1_5"] }]}>
        <Text
          numberOfLines={1}
          style={{
            color: colors.ink.subtle,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            fontWeight: "600",
          }}
        >
          {`${scopeLabel} · ${periodLabel}${taxonomyVersion ? ` · ${formatTaxonomyLabelVi(taxonomyVersion)}` : ""}`}
        </Text>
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
  flexOne: { flex: 1, minWidth: 0 },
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
  headerActions: {
    flexDirection: "row",
    alignItems: "center",
    flexShrink: 0,
  },
  actionIconBtn: {
    width: 44,
    height: 44,
    borderWidth: 1,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
  tickerBadgeRow: { flexDirection: "row", alignItems: "center", flexWrap: "wrap" },
  tickerChip: { borderCurve: "continuous" },
  exchangeChip: { borderWidth: StyleSheet.hairlineWidth, borderCurve: "continuous" },
  metaPillsRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
});
