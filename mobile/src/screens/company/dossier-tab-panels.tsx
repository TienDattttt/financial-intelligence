import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type {
  CompanyBenchmarksSummaryResponse,
  SourceDrawerRequest,
} from "@/api/queries/company";
import { formatNegativeEquityLabel, sanitizeTextVi } from "@/compliance/legal";
import {
  getCatalogRatioLabelVi,
  isCatalogRatioName,
} from "@/compliance/ratio-lineage-catalog";
import {
  ChevronRightIcon,
  EmptyState,
  ErrorRetry,
  SkeletonShimmer,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatRatioByTypeVi } from "@/utils/format-vn";

export {
  FilingsTabPreview,
  ModelTabPreview,
  QualityTabPreview,
} from "./dossier-secondary-tabs";

export interface RatiosTabPreviewProps {
  readonly ticker: string;
  readonly data?: CompanyBenchmarksSummaryResponse;
  readonly latestRatioRow: Record<string, unknown> | null;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
}

export function RatiosTabPreview({
  ticker,
  data,
  latestRatioRow,
  isLoading,
  isError,
  errorMessage,
  onRetry,
  onOpenSource,
}: RatiosTabPreviewProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const items = data?.items ?? [];
  const summaryPeriodEndDate =
    data?.period_end_date ??
    (typeof latestRatioRow?.period_end_date === "string"
      ? latestRatioRow.period_end_date
      : undefined);

  return (
    <View testID="s08-ratios-panel" style={{ gap: spacing[3] }}>
      {isLoading && !data ? (
        <SkeletonShimmer height={180} />
      ) : isError && !data ? (
        <ErrorRetry
          message={errorMessage ?? "Không thể tải chỉ số ngành."}
          onRetry={onRetry}
        />
      ) : items.length === 0 ? (
        <EmptyState
          title="Chưa có dữ liệu tỷ số"
          description="Chưa có dữ liệu đối chiếu tỷ số ngành cho kỳ báo cáo đã chọn."
        />
      ) : (
        <View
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
          {items.map((item) => {
            const rawFlag = latestRatioRow?.[`${item.metric_name}_flag`];
            const flagStr = typeof rawFlag === "string" ? rawFlag : null;
            const negEquity = formatNegativeEquityLabel(flagStr);
            const formatted =
              negEquity ?? formatRatioByTypeVi(item.company_value, item.format_type);
            const canInspect = isCatalogRatioName(item.metric_name);
            return (
              <Pressable
                key={item.metric_name}
                testID={`s08-ratio-row-${item.metric_name}`}
                disabled={!canInspect}
                onPress={() => {
                  if (canInspect) {
                    onOpenSource({
                      kind: "ratio",
                      ratioName: item.metric_name,
                      ticker,
                      periodEndDate: summaryPeriodEndDate,
                      labelVi: item.display_name_vn,
                      displayValue: formatted,
                      formatType: item.format_type,
                    });
                  }
                }}
                accessibilityRole="button"
                style={({ pressed }) => [
                  styles.listRow,
                  {
                    backgroundColor: pressed
                      ? colors.surface.surfaceHover
                      : colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.md,
                    padding: spacing["2_5"],
                    gap: spacing[2],
                  },
                ]}
              >
                <View style={styles.flexOne}>
                  <Text
                    style={{
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.bodyCompact.fontSize,
                      fontWeight: "600",
                    }}
                  >
                    {sanitizeTextVi(
                      item.display_name_vn,
                      getCatalogRatioLabelVi(item.metric_name),
                    )}
                  </Text>
                  <Text
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                    }}
                  >
                    {`Trung vị ngành: ${formatRatioByTypeVi(item.peer_median, item.format_type)}`}
                  </Text>
                </View>
                <Text
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.monoCell.fontSize,
                      fontWeight: "700",
                    },
                  ]}
                >
                  {formatted}
                </Text>
                <ChevronRightIcon size={15} color={colors.ink.subtle} />
              </Pressable>
            );
          })}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
  },
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  listRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
