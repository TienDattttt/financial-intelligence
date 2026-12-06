import React from "react";
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from "react-native";

import type { ScreenerItem } from "@/api/queries/screener";
import { formatNegativeEquityLabel } from "@/compliance/legal";
import { Button, LegalFooter, type PinnedTableColumn } from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentVi,
} from "@/utils/format-vn";

export const MAX_COMPARE_TICKERS = 5;
export const MIN_COMPARE_TICKERS = 2;

export function formatRoeTableCell(item: ScreenerItem): string {
  const negLabel = formatNegativeEquityLabel(item.roe_total_flag);
  if (negLabel) return negLabel;
  if (
    item.roe_total !== null &&
    item.roe_total !== undefined &&
    Number.isFinite(item.roe_total)
  ) {
    return formatPercentVi(item.roe_total);
  }
  return "—";
}

export const SCREENER_TABLE_COLUMNS: readonly PinnedTableColumn<ScreenerItem>[] = [
  {
    key: "calibrated_distress_prob",
    label: "1Y PD",
    minWidth: 74,
    sortable: true,
    renderCell: (row) => formatPercentVi(row.calibrated_distress_prob),
  },
  {
    key: "altman_z_double_prime",
    label: "Z″",
    minWidth: 72,
    sortable: true,
    renderCell: (row) => formatNumberVi(row.altman_z_double_prime, 2),
  },
  {
    key: "beneish_m8_score",
    label: "M-Score",
    minWidth: 76,
    sortable: true,
    renderCell: (row) => formatNumberVi(row.beneish_m8_score, 2),
  },
  {
    key: "piotroski_f_score",
    label: "F-Score",
    minWidth: 74,
    sortable: true,
    renderCell: (row) =>
      row.piotroski_f_score !== null &&
      row.piotroski_f_score !== undefined &&
      Number.isFinite(row.piotroski_f_score)
        ? `${formatIntegerVi(row.piotroski_f_score)}/9`
        : "—",
  },
  {
    key: "roe_total",
    label: "ROE",
    minWidth: 108,
    sortable: true,
    renderCell: (row) => formatRoeTableCell(row),
  },
  {
    key: "debt_to_equity",
    label: "Nợ/VCSH",
    minWidth: 82,
    sortable: true,
    renderCell: (row) => formatMultipleVi(row.debt_to_equity, 2),
  },
  {
    key: "red_flag_count",
    label: "Cờ đỏ",
    minWidth: 72,
    sortable: true,
    renderCell: (row) => formatIntegerVi(row.red_flag_count),
  },
];

export interface ScreenerListFooterProps {
  readonly itemsCount: number;
  readonly totalCount: number;
  readonly hasNextPage: boolean;
  readonly isFetchingNextPage: boolean;
  readonly isFetchNextPageError?: boolean;
  readonly bottomSpacer: number;
  readonly onLoadMore: () => void;
}

export function ScreenerListFooter({
  itemsCount,
  totalCount,
  hasNextPage,
  isFetchingNextPage,
  isFetchNextPageError = false,
  bottomSpacer,
  onLoadMore,
}: ScreenerListFooterProps): React.ReactElement {
  const { colors, spacing, typography } = useTheme();

  return (
    <View
      style={{
        paddingTop: spacing[3],
        paddingBottom: bottomSpacer,
        gap: spacing[3],
      }}
    >
      <View style={[styles.paginationBox, { gap: spacing[2] }]}>
        <Text
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.caption.fontSize,
              textAlign: "center",
            },
          ]}
        >
          {`Đang hiển thị ${formatIntegerVi(itemsCount)} / ${formatIntegerVi(totalCount)} doanh nghiệp`}
        </Text>

        {isFetchingNextPage ? (
          <View style={[styles.loadingMoreRow, { gap: spacing[2] }]}>
            <ActivityIndicator size="small" color={colors.brand.accentInk} />
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              Đang tải thêm 100 doanh nghiệp...
            </Text>
          </View>
        ) : isFetchNextPageError ? (
          <View style={[styles.retryMoreRow, { gap: spacing[2] }]}>
            <Text
              testID="s06-load-more-error"
              style={{
                color: colors.risk.high,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                textAlign: "center",
              }}
            >
              Không thể tải trang tiếp theo. Vui lòng thử lại.
            </Text>
            <Button
              testID="s06-load-more-retry-btn"
              title="Thử tải tiếp"
              variant="secondary"
              size="sm"
              onPress={onLoadMore}
            />
          </View>
        ) : hasNextPage ? (
          <Button
            testID="s06-load-more-btn"
            title="Tải thêm 100 doanh nghiệp"
            variant="secondary"
            size="sm"
            onPress={onLoadMore}
          />
        ) : null}
      </View>

      <LegalFooter />
    </View>
  );
}

export interface ScreenerCompareBarProps {
  readonly selectedTickers: readonly string[];
  readonly gutter: number;
  readonly onClear: () => void;
  readonly onCompare: () => void;
}

export function ScreenerCompareBar({
  selectedTickers,
  gutter,
  onClear,
  onCompare,
}: ScreenerCompareBarProps): React.ReactElement {
  const { colors, radius, spacing, typography, zIndex } = useTheme();

  return (
    <View
      testID="s06-compare-bar"
      style={[
        styles.compareBarWrap,
        {
          paddingHorizontal: gutter,
          paddingBottom: spacing[2],
          zIndex: zIndex.floatingCompareBar,
        },
      ]}
    >
      <View
        style={[
          styles.compareBarCard,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.brand.accentInk,
            borderRadius: radius.lg,
            paddingHorizontal: spacing[3],
            paddingVertical: spacing[2],
            gap: spacing[2],
          },
        ]}
      >
        <View style={styles.compareTextCol}>
          <Text
            numberOfLines={1}
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                fontWeight: "700",
              },
            ]}
          >
            {`So sánh ${selectedTickers.length}/${MAX_COMPARE_TICKERS} mã`}
          </Text>
          <Text
            numberOfLines={1}
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.caption.fontSize,
              },
            ]}
          >
            {selectedTickers.join(", ")}
          </Text>
        </View>

        <Pressable
          onPress={onClear}
          hitSlop={6}
          accessibilityRole="button"
          accessibilityLabel="Bỏ chọn so sánh"
          style={styles.clearCompareBtn}
        >
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "600",
            }}
          >
            Bỏ chọn
          </Text>
        </Pressable>

        <Button
          testID="s06-compare-go-btn"
          title={`So sánh (${selectedTickers.length})`}
          size="sm"
          variant="primary"
          onPress={onCompare}
        />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  paginationBox: {
    alignItems: "center",
  },
  loadingMoreRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
  },
  retryMoreRow: {
    alignItems: "center",
    justifyContent: "center",
  },
  compareBarWrap: {
    position: "absolute",
    left: 0,
    right: 0,
    bottom: 0,
  },
  compareBarCard: {
    borderWidth: 1.5,
    borderCurve: "continuous",
    flexDirection: "row",
    alignItems: "center",
  },
  compareTextCol: {
    flex: 1,
    minWidth: 0,
  },
  clearCompareBtn: {
    minHeight: 44,
    justifyContent: "center",
    paddingHorizontal: 6,
  },
});
