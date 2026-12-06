import React, { useCallback, useContext, useEffect, useMemo, useRef } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";
import { useQueryClient } from "@tanstack/react-query";

import { useMetaPeriodsQuery } from "@/api/queries/meta-and-issuers";
import {
  Button,
  CheckMarkIcon,
  ContinuitySheet,
  ContinuitySheetScrollView,
  ErrorRetry,
  SegmentedTabs,
  SkeletonShimmer,
} from "@/components";
import {
  DEFAULT_PERIOD_LABEL,
  useGlobalContext,
  type PeriodType,
  type StatementScope,
} from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatPeriodLabelVi,
} from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";
import { useOverlayController } from "./overlay-provider";

const SCOPE_OPTIONS: readonly {
  readonly key: StatementScope;
  readonly label: string;
  readonly testID: string;
}[] = [
  { key: "CONSOLIDATED", label: "Hợp nhất (HN)", testID: "o01-scope-CONSOLIDATED" },
  { key: "SEPARATE", label: "Công ty mẹ (CTM)", testID: "o01-scope-SEPARATE" },
];

const PERIOD_TYPE_OPTIONS: readonly {
  readonly key: PeriodType;
  readonly label: string;
  readonly testID: string;
}[] = [
  { key: "QUARTER", label: "Theo Quý", testID: "o01-period-type-QUARTER" },
  { key: "ANNUAL", label: "Theo Năm", testID: "o01-period-type-ANNUAL" },
];

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

export function GlobalContextSheet(): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const queryClient = useQueryClient();
  const {
    scope,
    periodEndDate,
    periodType,
    freshness,
    setScope,
    setPeriod,
    setPeriodType,
    setFreshness,
  } = useGlobalContext();
  const {
    contextSheetRef,
    isContextOpen,
    closeContextSheet,
    handleContextDismiss,
  } = useOverlayController();

  const metaQuery = useMetaPeriodsQuery({ enabled: isContextOpen });

  const prevContextRef = useRef({ scope, periodType, periodEndDate });
  useEffect(() => {
    const prev = prevContextRef.current;
    if (
      prev.scope !== scope ||
      prev.periodType !== periodType ||
      prev.periodEndDate !== periodEndDate
    ) {
      prevContextRef.current = { scope, periodType, periodEndDate };
      void queryClient.invalidateQueries({
        predicate: (query) => query.queryKey[0] !== "meta",
      });
    }
  }, [periodEndDate, periodType, queryClient, scope]);

  useEffect(() => {
    if (metaQuery.data?.freshness) {
      setFreshness(metaQuery.data.freshness);
    }
  }, [metaQuery.data?.freshness, setFreshness]);

  const availablePeriods = useMemo(() => {
    const scopeMap = metaQuery.data?.available_periods?.[scope];
    return scopeMap?.[periodType] ?? [];
  }, [metaQuery.data?.available_periods, periodType, scope]);

  const activeFreshness = metaQuery.data?.freshness ?? freshness;
  const bctcDateRaw =
    activeFreshness?.bctc_latest_period_end_date ?? metaQuery.data?.published_at ?? null;
  const eodDateRaw = activeFreshness?.market_prices_latest_trade_date ?? null;
  const regulatoryDateRaw = activeFreshness?.regulatory_latest_event_date ?? null;

  const handleScopeChange = useCallback(
    (nextScope: StatementScope) => {
      setScope(nextScope);
      const nextPeriods =
        metaQuery.data?.available_periods?.[nextScope]?.[periodType] ?? [];
      if (
        periodEndDate &&
        metaQuery.data?.available_periods &&
        !nextPeriods.includes(periodEndDate)
      ) {
        setPeriod(null, DEFAULT_PERIOD_LABEL);
      }
    },
    [metaQuery.data?.available_periods, periodEndDate, periodType, setPeriod, setScope],
  );

  const handlePeriodTypeChange = useCallback(
    (nextType: PeriodType) => {
      setPeriodType(nextType);
      setPeriod(null, DEFAULT_PERIOD_LABEL);
    },
    [setPeriod, setPeriodType],
  );

  const handleSelectPeriod = useCallback(
    (isoDate: string | null) => {
      void triggerFilterToggleHaptic();
      if (isoDate === null) {
        setPeriod(null, DEFAULT_PERIOD_LABEL);
      } else {
        setPeriod(isoDate, formatPeriodLabelVi(isoDate, periodType));
      }
    },
    [periodType, setPeriod],
  );

  const maxScale = typography.numericRules.dynamicType.chromeMaxScale;

  return (
    <ContinuitySheet
      testID="o01-context-sheet"
      sheetRef={contextSheetRef}
      initialSnapIndex={1}
      onDismiss={handleContextDismiss}
      title="Bối cảnh toàn cục"
      subtitle="Phạm vi báo cáo, kỳ phân tích & độ tươi dữ liệu 3 tầng"
    >
      <ContinuitySheetScrollView
        style={styles.scrollArea}
        contentContainerStyle={[
          styles.scrollContent,
          { padding: spacing[4], gap: spacing[4] },
        ]}
      >
        {/* 1. Statement Scope */}
        <View style={{ gap: spacing["1_5"] }}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              lineHeight: typography.scale.label.lineHeight,
              fontWeight: "600",
            }}
          >
            Phạm vi Báo cáo Tài chính
          </Text>
          <SegmentedTabs
            testID="o01-scope-tabs"
            options={SCOPE_OPTIONS}
            value={scope}
            onChange={handleScopeChange}
          />
        </View>

        {/* 2. Period Type + Period Selection */}
        <View style={{ gap: spacing[2] }}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              lineHeight: typography.scale.label.lineHeight,
              fontWeight: "600",
            }}
          >
            Kỳ báo cáo phân tích
          </Text>
          <SegmentedTabs
            testID="o01-period-type-tabs"
            options={PERIOD_TYPE_OPTIONS}
            value={periodType}
            onChange={handlePeriodTypeChange}
          />

          <Pressable
            testID="o01-period-latest"
            onPress={() => handleSelectPeriod(null)}
            accessibilityRole="button"
            accessibilityLabel="Chọn kỳ báo cáo mới nhất (mặc định)"
            accessibilityState={{ selected: periodEndDate === null }}
            style={({ pressed }) => [
              styles.periodRow,
              {
                borderRadius: radius.md,
                borderColor:
                  periodEndDate === null ? colors.brand.accentInk : colors.border.default,
                backgroundColor:
                  periodEndDate === null
                    ? colors.brand.accentSoft
                    : pressed
                      ? colors.surface.surfaceHover
                      : colors.surface.surface,
                paddingHorizontal: spacing[3],
              },
            ]}
          >
            <Text
              maxFontSizeMultiplier={maxScale}
              style={{
                color: periodEndDate === null ? colors.brand.accentInk : colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                fontWeight: periodEndDate === null ? "700" : "500",
              }}
            >
              Mới nhất (Mặc định)
            </Text>
            {periodEndDate === null ? (
              <CheckMarkIcon size={16} color={colors.brand.accentInk} />
            ) : null}
          </Pressable>

          {metaQuery.isLoading && !metaQuery.data ? (
            <View style={{ gap: spacing[2] }} testID="o01-periods-loading">
              <SkeletonShimmer height={44} />
              <SkeletonShimmer height={44} />
            </View>
          ) : metaQuery.error && !metaQuery.data ? (
            <ErrorRetry
              testID="o01-periods-error"
              title="Không tải được danh sách kỳ"
              message={metaQuery.error.message}
              onRetry={() => {
                void metaQuery.refetch();
              }}
            />
          ) : availablePeriods.length === 0 ? (
            <Text
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                lineHeight: typography.scale.bodyCompact.lineHeight,
              }}
            >
              Chưa có danh sách kỳ chi tiết cho phạm vi này.
            </Text>
          ) : (
            <View style={[styles.periodGrid, { gap: spacing[2] }]}>
              {availablePeriods.slice(0, 12).map((isoDate) => {
                const isSelected = periodEndDate === isoDate;
                const label = formatPeriodLabelVi(isoDate, periodType);
                return (
                  <Pressable
                    key={isoDate}
                    testID={`o01-period-${isoDate}`}
                    onPress={() => handleSelectPeriod(isoDate)}
                    accessibilityRole="button"
                    accessibilityState={{ selected: isSelected }}
                    accessibilityLabel={`Chọn kỳ ${label}, kết thúc ${formatDateVi(isoDate)}`}
                    style={({ pressed }) => [
                      styles.periodCell,
                      {
                        borderRadius: radius.md,
                        borderColor: isSelected
                          ? colors.brand.accentInk
                          : colors.border.default,
                        backgroundColor: isSelected
                          ? colors.brand.accentSoft
                          : pressed
                            ? colors.surface.surfaceHover
                            : colors.surface.surface,
                        paddingHorizontal: spacing[3],
                        paddingVertical: spacing[2],
                      },
                    ]}
                  >
                    <View style={styles.periodCellText}>
                      <Text
                        numberOfLines={1}
                        maxFontSizeMultiplier={maxScale}
                        style={{
                          color: isSelected ? colors.brand.accentInk : colors.ink.primary,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.label.fontSize,
                          fontWeight: isSelected ? "700" : "600",
                        }}
                      >
                        {label}
                      </Text>
                      <Text
                        numberOfLines={1}
                        maxFontSizeMultiplier={maxScale}
                        style={[
                          TABULAR_NUMS_STYLE,
                          {
                            color: isSelected ? colors.brand.accentInk : colors.ink.subtle,
                            fontFamily: typography.fontFamily.monoPrimary,
                            fontSize: typography.scale.caption.fontSize,
                          },
                        ]}
                      >
                        {formatDateVi(isoDate)}
                      </Text>
                    </View>
                    {isSelected ? (
                      <CheckMarkIcon size={14} color={colors.brand.accentInk} />
                    ) : null}
                  </Pressable>
                );
              })}
            </View>
          )}
        </View>

        {/* 3. 3-Tier Freshness Card */}
        <View
          testID="o01-freshness-card"
          accessibilityLabel="Độ tươi dữ liệu ba tầng"
          style={[
            styles.freshnessCard,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderColor: colors.border.default,
              borderRadius: radius.lg,
              padding: spacing[3],
              gap: spacing[2],
            },
          ]}
        >
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.cardTitle.fontSize,
              lineHeight: typography.scale.cardTitle.lineHeight,
              fontWeight: "600",
            }}
          >
            Độ tươi Dữ liệu 3 Tầng (Point-in-Time)
          </Text>

          <FreshnessRow
            testID="o01-freshness-bctc"
            label="BCTC chuẩn hóa (TT99/2025)"
            value={bctcDateRaw ? formatDateVi(bctcDateRaw) : "Kỳ mới nhất"}
            tone="up"
          />
          <FreshnessRow
            testID="o01-freshness-eod"
            label="Giá EOD & Merton DTD"
            value={eodDateRaw ? formatDateVi(eodDateRaw) : "Theo phiên niêm yết"}
            tone="up"
          />
          <FreshnessRow
            testID="o01-freshness-regulatory"
            label="Văn bản pháp lý & Kiểm toán"
            value={regulatoryDateRaw ? formatDateVi(regulatoryDateRaw) : "Theo công bố Sở"}
            tone="accent"
          />

          {activeFreshness?.bctc_snapshot_id ? (
            <Text
              numberOfLines={1}
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.subtle,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.caption.fontSize,
                },
              ]}
            >
              Snapshot: {activeFreshness.bctc_snapshot_id}
            </Text>
          ) : null}
        </View>
      </ContinuitySheetScrollView>

      <View
        testID="o01-footer-bar"
        style={[
          styles.footerBar,
          {
            backgroundColor: colors.surface.surface,
            borderTopColor: colors.border.default,
            paddingHorizontal: spacing[4],
            paddingTop: spacing[3],
            paddingBottom: Math.max(spacing[4], insets.bottom + spacing[2]),
          },
        ]}
      >
        <Button
          testID="o01-apply-btn"
          title="Áp dụng toàn hệ thống"
          variant="primary"
          fullWidth
          onPress={closeContextSheet}
        />
      </View>
    </ContinuitySheet>
  );
}

function FreshnessRow({
  testID,
  label,
  value,
  tone,
}: {
  readonly testID: string;
  readonly label: string;
  readonly value: string;
  readonly tone: "up" | "accent";
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const maxScale = typography.numericRules.dynamicType.chromeMaxScale;
  const badgeBg = tone === "up" ? colors.risk.lowSoft : colors.brand.accentSoft;
  const badgeFg = tone === "up" ? colors.risk.low : colors.brand.accentInk;

  return (
    <View
      testID={testID}
      style={[
        styles.freshnessRow,
        {
          borderBottomColor: colors.border.default,
          paddingVertical: spacing["1_5"],
          gap: spacing[2],
        },
      ]}
    >
      <Text
        numberOfLines={1}
        style={{
          color: colors.ink.muted,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.bodyCompact.fontSize,
          flex: 1,
          flexShrink: 1,
        }}
      >
        {label}
      </Text>
      <View
        style={[
          styles.freshnessBadge,
          {
            backgroundColor: badgeBg,
            borderRadius: radius.sm,
            paddingHorizontal: spacing[2],
            paddingVertical: 3,
          },
        ]}
      >
        <Text
          maxFontSizeMultiplier={maxScale}
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: badgeFg,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "600",
            },
          ]}
        >
          {value}
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  scrollArea: {
    flex: 1,
    minHeight: 0,
  },
  scrollContent: {
    flexGrow: 1,
  },
  footerBar: {
    borderTopWidth: 1,
  },
  periodRow: {
    minHeight: 44,
    borderWidth: 1,
    borderCurve: "continuous",
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  periodGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  periodCell: {
    minHeight: 44,
    minWidth: 148,
    flexGrow: 1,
    flexBasis: "46%",
    borderWidth: 1,
    borderCurve: "continuous",
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 6,
  },
  periodCellText: {
    flex: 1,
    minWidth: 0,
  },
  freshnessCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  freshnessRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderBottomWidth: StyleSheet.hairlineWidth,
  },
  freshnessBadge: {
    flexShrink: 0,
  },
});
