import React, { useCallback, useContext, useState } from "react";
import {
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";
import { useQueryClient } from "@tanstack/react-query";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import {
  FORENSIC_ANALYST_ROLES,
  FORENSIC_INVESTIGATIONS_KEY,
  useForensicInvestigationsQuery,
  type RunStatus,
} from "@/api/queries/forensic-agent";
import {
  Button,
  ChevronRightIcon,
  ContinuityTopBar,
  EmptyState,
  ErrorRetry,
  LegalFooter,
  PermissionGate,
  SkeletonShimmer,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatIntegerVi } from "@/utils/format-vn";
import {
  RUN_STATUS_META,
  formatDateTimeVi,
  formatExecutionModeLabelVi,
  formatForensicErrorVi,
  type SemanticTone,
} from "./forensic-helpers";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };
const PAGE_LIMIT = 20;

type StatusFilterOption = "ALL" | RunStatus;

const STATUS_FILTER_PILLS: readonly {
  readonly key: StatusFilterOption;
  readonly labelVi: string;
}[] = [
  { key: "ALL", labelVi: "Tất cả" },
  { key: "COMPLETED", labelVi: "Hoàn tất" },
  { key: "AWAITING_HUMAN", labelVi: "Chờ thẩm định" },
  { key: "RUNNING", labelVi: "Đang chạy" },
  { key: "ABSTAINED", labelVi: "Bảo lưu" },
  { key: "FAILED", labelVi: "Lỗi" },
];

function resolveToneColors(
  tone: SemanticTone,
  colors: ReturnType<typeof useTheme>["colors"],
): { readonly bg: string; readonly fg: string } {
  if (tone === "low") return { bg: colors.risk.lowSoft, fg: colors.risk.low };
  if (tone === "mid") return { bg: colors.risk.midSoft, fg: colors.risk.mid };
  if (tone === "high") return { bg: colors.risk.highSoft, fg: colors.risk.high };
  if (tone === "accent") return { bg: colors.brand.accentSoft, fg: colors.brand.accentInk };
  return { bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
}

function AuthenticatedInvestigationsList(): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const [tickerInput, setTickerInput] = useState("");
  const [appliedTicker, setAppliedTicker] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilterOption>("ALL");
  const [offset, setOffset] = useState(0);

  const listQuery = useForensicInvestigationsQuery({
    ticker: appliedTicker || undefined,
    status: statusFilter === "ALL" ? undefined : statusFilter,
    limit: PAGE_LIMIT,
    offset,
  });

  const handleApplyTicker = useCallback(() => {
    const cleaned = tickerInput.trim().toUpperCase().replace(/[^A-Z0-9]/g, "");
    setAppliedTicker(cleaned);
    setOffset(0);
  }, [tickerInput]);

  const handleClearTicker = useCallback(() => {
    setTickerInput("");
    setAppliedTicker("");
    setOffset(0);
  }, []);

  const items = listQuery.data?.items ?? [];
  const total = listQuery.data?.total ?? 0;
  const hasPrevPage = offset > 0;
  const hasNextPage = offset + items.length < total;

  return (
    <View style={{ gap: spacing[3] }}>
      <View
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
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
            fontSize: typography.scale.sectionTitle.fontSize,
            fontWeight: "700",
          }}
        >
          Bộ lọc phiên điều tra AI
        </Text>

        <View style={[styles.searchRow, { gap: spacing[2] }]}>
          <TextInput
            testID="forensic-history-ticker-input"
            value={tickerInput}
            onChangeText={setTickerInput}
            onSubmitEditing={handleApplyTicker}
            placeholder="Lọc theo mã CK (VD: DGC, HPG)"
            placeholderTextColor={colors.ink.subtle}
            autoCapitalize="characters"
            autoCorrect={false}
            maxLength={10}
            returnKeyType="search"
            accessibilityLabel="Nhập mã chứng khoán để lọc lịch sử điều tra"
            style={[
              styles.input,
              {
                backgroundColor: colors.surface.surfaceMuted,
                borderColor: colors.border.strong,
                borderRadius: radius.md,
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                paddingHorizontal: spacing[3],
              },
            ]}
          />
          <Button
            testID="forensic-history-apply-ticker-btn"
            title="Lọc"
            variant="secondary"
            size="sm"
            onPress={handleApplyTicker}
          />
          {appliedTicker ? (
            <Button
              testID="forensic-history-clear-ticker-btn"
              title="Xóa"
              variant="ghost"
              size="sm"
              onPress={handleClearTicker}
            />
          ) : null}
        </View>

        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{ gap: spacing["1_5"] }}
        >
          {STATUS_FILTER_PILLS.map((pill) => {
            const selected = statusFilter === pill.key;
            return (
              <Pressable
                key={pill.key}
                testID={`forensic-history-status-${pill.key}`}
                onPress={() => {
                  setStatusFilter(pill.key);
                  setOffset(0);
                }}
                accessibilityRole="button"
                accessibilityLabel={`Lọc trạng thái ${pill.labelVi}`}
                accessibilityState={{ selected }}
                style={({ pressed }) => [
                  styles.filterPill,
                  {
                    backgroundColor: selected
                      ? colors.brand.primary
                      : pressed
                        ? colors.surface.surfaceHover
                        : colors.surface.surfaceMuted,
                    borderColor: selected ? colors.brand.primary : colors.border.default,
                    borderRadius: radius.pill,
                    paddingHorizontal: spacing["2_5"],
                    paddingVertical: spacing["1_5"],
                  },
                ]}
              >
                <Text
                  style={{
                    color: selected ? colors.brand.primaryForeground : colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "600",
                  }}
                >
                  {pill.labelVi}
                </Text>
              </Pressable>
            );
          })}
        </ScrollView>
      </View>

      {listQuery.isLoading && !listQuery.data ? (
        <View testID="forensic-history-loading" style={{ gap: spacing[2] }}>
          <SkeletonShimmer height={76} />
          <SkeletonShimmer height={76} />
        </View>
      ) : listQuery.isError && !listQuery.data ? (
        <ErrorRetry
          testID="forensic-history-error"
          title="Không thể tải lịch sử điều tra"
          message={formatForensicErrorVi(listQuery.error)}
          onRetry={() => {
            void listQuery.refetch();
          }}
        />
      ) : items.length === 0 ? (
        <EmptyState
          testID="forensic-history-empty"
          title="Chưa có phiên điều tra phù hợp"
          description="Mở hồ sơ doanh nghiệp bất kỳ và chọn Điều tra AI để khởi tạo hồ sơ kiểm chứng định lượng."
          actionLabel="Mở Sàng lọc doanh nghiệp"
          onAction={() => router.push("/(tabs)/screener" as Href)}
        />
      ) : (
        <View style={{ gap: spacing[2] }}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {`Tổng cộng ${formatIntegerVi(total)} phiên điều tra`}
          </Text>

          {items.map((run) => {
            const statusMeta = RUN_STATUS_META[run.status];
            const toneColors = resolveToneColors(statusMeta.tone, colors);
            return (
              <Pressable
                key={run.run_id}
                testID={`forensic-history-row-${run.run_id}`}
                onPress={() =>
                  router.push(`/investigations/${encodeURIComponent(run.run_id)}` as Href)
                }
                accessibilityRole="button"
                accessibilityLabel={`Mở hồ sơ điều tra ${run.ticker} trạng thái ${statusMeta.labelVi}`}
                style={({ pressed }) => [
                  styles.rowCard,
                  {
                    backgroundColor: pressed
                      ? colors.surface.surfaceHover
                      : colors.surface.surface,
                    borderColor: colors.border.default,
                    borderRadius: radius.lg,
                    padding: spacing[3],
                    gap: spacing[2],
                  },
                ]}
              >
                <View style={[styles.flexOne, { gap: spacing[1] }]}>
                  <View style={[styles.rowHeader, { gap: spacing[2] }]}>
                    <Text
                      style={[
                        TABULAR_NUMS_STYLE,
                        {
                          color: colors.ink.primary,
                          fontFamily: typography.fontFamily.monoPrimary,
                          fontSize: typography.scale.cardTitle.fontSize,
                          fontWeight: "700",
                        },
                      ]}
                    >
                      {run.ticker}
                    </Text>
                    <View
                      style={{
                        backgroundColor: toneColors.bg,
                        borderRadius: radius.sm,
                        paddingHorizontal: spacing[2],
                        paddingVertical: 2,
                      }}
                    >
                      <Text
                        style={{
                          color: toneColors.fg,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.caption.fontSize,
                          fontWeight: "700",
                        }}
                      >
                        {statusMeta.labelVi}
                      </Text>
                    </View>
                  </View>

                  <Text
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                    }}
                  >
                    {formatExecutionModeLabelVi(run.execution_mode)}
                  </Text>

                  <Text
                    style={[
                      TABULAR_NUMS_STYLE,
                      {
                        color: colors.ink.subtle,
                        fontFamily: typography.fontFamily.monoPrimary,
                        fontSize: typography.scale.caption.fontSize,
                      },
                    ]}
                  >
                    {formatDateTimeVi(run.created_at)}
                  </Text>
                </View>

                <ChevronRightIcon size={18} color={colors.ink.subtle} />
              </Pressable>
            );
          })}

          {hasPrevPage || hasNextPage ? (
            <View style={[styles.paginationRow, { gap: spacing[2] }]}>
              <Button
                testID="forensic-history-prev-btn"
                title="Trang trước"
                variant="secondary"
                size="sm"
                disabled={!hasPrevPage}
                onPress={() => setOffset((prev) => Math.max(0, prev - PAGE_LIMIT))}
              />
              <Button
                testID="forensic-history-next-btn"
                title="Trang tiếp"
                variant="secondary"
                size="sm"
                disabled={!hasNextPage}
                onPress={() => setOffset((prev) => prev + PAGE_LIMIT)}
              />
            </View>
          ) : null}
        </View>
      )}

      <LegalFooter showLaws />
    </View>
  );
}

export function InvestigationsListScreen(): React.ReactElement {
  const queryClient = useQueryClient();
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, spacing } = useTheme();
  const [isRefreshing, setIsRefreshing] = useState(false);

  const handlePullRefresh = useCallback(async () => {
    setIsRefreshing(true);
    try {
      await queryClient.invalidateQueries({ queryKey: FORENSIC_INVESTIGATIONS_KEY });
    } finally {
      setIsRefreshing(false);
    }
  }, [queryClient]);

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  return (
    <View
      testID="forensic-investigations-list-screen"
      style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}
    >
      <ContinuityTopBar
        variant="push"
        title="Lịch sử điều tra AI"
        subtitle="Danh sách hồ sơ cảnh báo sớm đã kiểm chứng"
      />
      <ScrollView
        style={styles.flexOne}
        contentInsetAdjustmentBehavior="automatic"
        keyboardShouldPersistTaps="handled"
        refreshControl={
          <RefreshControl
            refreshing={isRefreshing}
            onRefresh={() => {
              void handlePullRefresh();
            }}
            tintColor={colors.brand.accentInk}
          />
        }
        contentContainerStyle={{
          paddingHorizontal: gutter,
          paddingTop: spacing[3],
          paddingBottom: spacing[8] + insets.bottom,
          gap: spacing[3],
        }}
      >
        <PermissionGate allowedRoles={FORENSIC_ANALYST_ROLES}>
          <AuthenticatedInvestigationsList />
        </PermissionGate>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  searchRow: { flexDirection: "row", alignItems: "center" },
  input: { flex: 1, minHeight: 40, borderWidth: 1 },
  filterPill: { borderWidth: 1, minHeight: 34, justifyContent: "center" },
  rowCard: {
    flexDirection: "row",
    alignItems: "center",
    borderWidth: 1,
    borderCurve: "continuous",
  },
  rowHeader: { flexDirection: "row", alignItems: "center", flexWrap: "wrap" },
  paginationRow: { flexDirection: "row", justifyContent: "space-between" },
});
