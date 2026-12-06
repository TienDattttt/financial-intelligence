import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type {
  AnomalyDriversResponse,
  CompanyFilingItem,
  CompanyMarketOverlayResponse,
  MLScoreItem,
  RedFlagItem,
  SourceDrawerRequest,
} from "@/api/queries/company";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  STATEMENT_TYPE_LABELS_VI,
  formatAuditOpinionLabelVi,
  formatAuditStatusLabelVi,
  formatModelRoleLabelVi,
  formatRedFlagCodeLabelVi,
  formatTaxonomyLabelVi,
  sanitizeFilingReference,
} from "@/compliance/ratio-lineage-catalog";
import {
  ChevronRightIcon,
  EmptyState,
  ErrorRetry,
  RiskTierBadge,
  SkeletonShimmer,
} from "@/components";
import type { PeriodType } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  formatDateVi,
  formatIntegerVi,
  formatNumberVi,
  formatPercentVi,
  formatPeriodLabelVi,
} from "@/utils/format-vn";

export function QualityTabPreview({
  activeRedFlags,
  onOpenRedFlagSource,
}: {
  readonly activeRedFlags: readonly RedFlagItem[];
  readonly onOpenRedFlagSource: (flag: RedFlagItem) => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  return (
    <View testID="s08-quality-panel" style={{ gap: spacing[3] }}>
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
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            fontWeight: "600",
          }}
        >
          Danh sách cờ đỏ kế toán
        </Text>
        {activeRedFlags.length === 0 ? (
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
            }}
          >
            Không ghi nhận cờ đỏ kế toán nào trong kỳ đã chọn.
          </Text>
        ) : (
          activeRedFlags.map((flag, idx) => (
            <Pressable
              key={`${flag.flag_code}-${idx}`}
              testID={`s08-quality-flag-${idx}`}
              onPress={() => onOpenRedFlagSource(flag)}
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
                    flag.flag_title_vn,
                    formatRedFlagCodeLabelVi(flag.flag_code),
                  )}
                </Text>
                <Text
                  style={{
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                  }}
                >
                  {sanitizeTextVi(flag.explanation_text_vn, "")}
                </Text>
              </View>
              <ChevronRightIcon size={15} color={colors.ink.subtle} />
            </Pressable>
          ))
        )}
      </View>
    </View>
  );
}

export function ModelTabPreview({
  latestMl,
  anomalyDrivers,
  marketOverlay,
  onOpenModelSource,
}: {
  readonly latestMl: MLScoreItem | null;
  readonly anomalyDrivers?: AnomalyDriversResponse;
  readonly marketOverlay?: CompanyMarketOverlayResponse;
  readonly onOpenModelSource: (
    title: string,
    primaryLabel: string,
    primaryValue: string,
    ml: MLScoreItem,
  ) => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  return (
    <View testID="s08-model-summary-panel" style={{ gap: spacing[3] }}>
      {!latestMl ? (
        <EmptyState
          title="Chưa có kết quả mô hình định lượng"
          description="Doanh nghiệp chưa có đủ chuỗi kỳ công bố hợp lệ để đánh giá mô hình cho lát cắt này."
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
          <View style={styles.sectionHeaderRow}>
            <Text
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.sectionTitle.fontSize,
                fontWeight: "600",
              }}
            >
              Tổng hợp mô hình định lượng & SHAP
            </Text>
            <RiskTierBadge tier={latestMl.risk_tier} compact />
          </View>

          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {`${formatModelRoleLabelVi(latestMl.model_role)} · Phiên bản ${latestMl.model_version ?? "mới nhất"}`}
          </Text>

          <Pressable
            testID="s08-model-inspect-btn"
            onPress={() =>
              onOpenModelSource(
                "Xác suất kiệt quệ 1 năm (1Y PD)",
                "Mô hình hiệu chỉnh toàn chu kỳ",
                formatPercentVi(latestMl.calibrated_distress_prob, { decimals: 1 }),
                latestMl,
              )
            }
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
                Kiểm chứng nguồn dữ liệu mô hình
              </Text>
              <Text
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                }}
              >
                {`1Y PD: ${formatPercentVi(latestMl.calibrated_distress_prob, { decimals: 1 })} · Z″: ${formatNumberVi(latestMl.altman_z_double_prime, 2)} · F-Score: ${formatIntegerVi(latestMl.piotroski_f_score)}/9`}
              </Text>
            </View>
            <ChevronRightIcon size={15} color={colors.ink.subtle} />
          </Pressable>

          {anomalyDrivers ? (
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {`Phân vị bất thường đa biến: ${formatPercentVi(anomalyDrivers.anomaly_percentile_rank, { alreadyPercent: true, decimals: 1 })}`}
            </Text>
          ) : null}

          {marketOverlay?.as_of ? (
            <Text
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {`Dữ liệu giá & sự kiện thị trường cập nhật đến ${formatDateVi(marketOverlay.as_of)}`}
            </Text>
          ) : null}
        </View>
      )}
    </View>
  );
}

export function FilingsTabPreview({
  ticker,
  periodType,
  filings,
  isLoading,
  isError,
  errorMessage,
  onRetry,
  onOpenSource,
}: {
  readonly ticker: string;
  readonly periodType: PeriodType;
  readonly filings: readonly CompanyFilingItem[];
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  return (
    <View testID="s08-filings-panel" style={{ gap: spacing[3] }}>
      {isLoading && filings.length === 0 ? (
        <SkeletonShimmer height={140} />
      ) : isError && filings.length === 0 ? (
        <ErrorRetry
          message={errorMessage ?? "Không thể tải danh sách tài liệu."}
          onRetry={onRetry}
        />
      ) : filings.length === 0 ? (
        <EmptyState
          title="Chưa có hồ sơ công bố"
          description="Chưa ghi nhận hồ sơ BCTC nào cho phạm vi báo cáo đã chọn."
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
          {filings.map((filing, idx) => {
            const periodText = filing.period_end_date
              ? formatPeriodLabelVi(filing.period_end_date, filing.period_type ?? periodType)
              : "Kỳ công bố";
            const auditText = formatAuditStatusLabelVi(filing.audit_status);
            const opinionText = formatAuditOpinionLabelVi(filing.audit_opinion);
            return (
              <Pressable
                key={`${filing.filing_id}-${idx}`}
                testID={`s08-filing-row-${idx}`}
                onPress={() =>
                  onOpenSource({
                    kind: "statement_row",
                    title: `${STATEMENT_TYPE_LABELS_VI[filing.statement_type ?? ""] ?? "Hồ sơ BCTC"} · ${periodText}`,
                    ticker,
                    provenance: {
                      primaryLabel: "Trạng thái kiểm toán",
                      primaryValue: auditText,
                      statusLabel: filing.has_restatement ? "Có điều chỉnh hồi tố" : auditText,
                      statusTone: filing.has_restatement ? "mid" : "low",
                      periodEndDate: filing.period_end_date,
                      periodType: filing.period_type,
                      statementScope: filing.statement_scope,
                      taxonomyVersion: filing.taxonomy_version,
                      filingId: filing.filing_id,
                      auditStatus: filing.audit_status,
                      auditOpinion: filing.audit_opinion,
                      publishedAt: filing.published_at,
                      publishedAtBasis: filing.published_at_basis,
                      effectiveAvailableAt: filing.effective_available_at,
                      sourceProvider: filing.source_provider,
                      explanationVi: opinionText ? `Ý kiến kiểm toán: ${opinionText}` : undefined,
                    },
                  })
                }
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
                    {`${STATEMENT_TYPE_LABELS_VI[filing.statement_type ?? ""] ?? "Báo cáo tài chính"} · ${periodText}`}
                  </Text>
                  <Text
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      marginTop: 2,
                    }}
                  >
                    {`${sanitizeFilingReference(filing.filing_id, periodText)} · ${auditText} · ${formatTaxonomyLabelVi(filing.taxonomy_version)}`}
                  </Text>
                </View>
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
  flexOne: { flex: 1 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  sectionHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  listRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
