import React, { useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import type { CompanyFilingItem, SourceDrawerRequest } from "@/api/queries/company";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  PUBLISHED_AT_BASIS_LABELS_VI,
  STATEMENT_TYPE_LABELS_VI,
  formatAuditOpinionLabelVi,
  formatAuditStatusLabelVi,
  formatSourceProviderLabelVi,
  formatTaxonomyLabelVi,
  sanitizeFilingReference,
} from "@/compliance/ratio-lineage-catalog";
import {
  ChevronRightIcon,
  EmptyState,
  ErrorRetry,
  SkeletonShimmer,
} from "@/components";
import { STATEMENT_SCOPE_LABELS, type PeriodType } from "@/context/global-context";
import { extractNonOriginalRevisionReason } from "../company-dossier-utils";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatIntegerVi,
  formatPeriodLabelVi,
} from "@/utils/format-vn";

type FilingsFilter = "all" | "audited" | "restated";

export interface FilingsTabProps {
  readonly ticker: string;
  readonly periodType: PeriodType;
  readonly filings: readonly CompanyFilingItem[];
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
}

const ADVERSE_OPINIONS = new Set(["QUALIFIED", "EXCEPT_FOR", "ADVERSE", "DISCLAIMER"]);

export function FilingsTab({
  ticker,
  periodType,
  filings,
  isLoading,
  isError,
  errorMessage,
  onRetry,
  onOpenSource,
}: FilingsTabProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [filter, setFilter] = useState<FilingsFilter>("all");

  const sortedFilings = useMemo(
    () =>
      [...filings].sort((a, b) => {
        const periodCmp = (b.period_end_date ?? "").localeCompare(a.period_end_date ?? "");
        if (periodCmp !== 0) return periodCmp;
        const pubCmp = (b.published_at ?? "").localeCompare(a.published_at ?? "");
        if (pubCmp !== 0) return pubCmp;
        return (b.revision_no ?? 0) - (a.revision_no ?? 0);
      }),
    [filings],
  );

  const restatedCount = useMemo(
    () => sortedFilings.filter((f) => f.has_restatement).length,
    [sortedFilings],
  );

  const filteredFilings = useMemo(() => {
    if (filter === "audited") {
      return sortedFilings.filter((f) => f.audit_status?.toUpperCase() === "AUDITED");
    }
    if (filter === "restated") {
      return sortedFilings.filter((f) => f.has_restatement);
    }
    return sortedFilings;
  }, [filter, sortedFilings]);

  const filterChips: readonly {
    readonly key: FilingsFilter;
    readonly label: string;
    readonly testID: string;
  }[] = [
    { key: "all", label: `Tất cả (${formatIntegerVi(sortedFilings.length)})`, testID: "s13-filter-all" },
    { key: "audited", label: "Đã kiểm toán", testID: "s13-filter-audited" },
    {
      key: "restated",
      label: `Có hồi tố (${formatIntegerVi(restatedCount)})`,
      testID: "s13-filter-restated",
    },
  ];

  const resolveAuditBadgeColors = (auditStatus: string | null | undefined) => {
    const key = auditStatus?.trim().toUpperCase();
    if (key === "AUDITED") {
      return { bg: colors.risk.lowSoft, fg: colors.risk.low };
    }
    if (key === "REVIEWED") {
      return { bg: colors.brand.accentSoft, fg: colors.brand.accentInk };
    }
    return { bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
  };

  if (isLoading && sortedFilings.length === 0) {
    return (
      <View testID="s08-filings-panel" style={{ gap: spacing[3] }}>
        <SkeletonShimmer height={140} />
        <SkeletonShimmer height={140} />
      </View>
    );
  }

  if (isError && sortedFilings.length === 0) {
    return (
      <View testID="s08-filings-panel" style={{ gap: spacing[3] }}>
        <ErrorRetry
          message={errorMessage ?? "Không thể tải danh sách hồ sơ BCTC."}
          onRetry={onRetry}
        />
      </View>
    );
  }

  if (sortedFilings.length === 0) {
    return (
      <View testID="s08-filings-panel" style={{ gap: spacing[3] }}>
        <EmptyState
          title="Chưa có hồ sơ công bố"
          description="Chưa ghi nhận hồ sơ BCTC nào cho phạm vi báo cáo đã chọn."
        />
      </View>
    );
  }

  return (
    <View testID="s08-filings-panel" style={{ gap: spacing[3] }}>
      <View
        testID="s13-filings-summary"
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
        <View style={[styles.sectionHeaderRow, { gap: spacing[2] }]}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              fontWeight: "600",
              flex: 1,
            }}
          >
            Lịch sử công bố BCTC &amp; Kiểm toán
          </Text>
          <Text
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              },
            ]}
          >
            {`${formatIntegerVi(sortedFilings.length)} hồ sơ`}
          </Text>
        </View>

        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={{ gap: spacing["1_5"] }}
        >
          {filterChips.map((chip) => {
            const active = filter === chip.key;
            return (
              <Pressable
                key={chip.key}
                testID={chip.testID}
                onPress={() => setFilter(chip.key)}
                hitSlop={{ top: 6, bottom: 6, left: 4, right: 4 }}
                accessibilityRole="tab"
                accessibilityLabel={`Lọc hồ sơ: ${chip.label}`}
                accessibilityState={{ selected: active }}
                style={({ pressed }) => [
                  styles.filterChip,
                  {
                    backgroundColor: active
                      ? colors.brand.primary
                      : pressed
                        ? colors.surface.surfaceHover
                        : colors.surface.surfaceMuted,
                    borderColor: active ? colors.brand.primary : colors.border.default,
                    borderRadius: radius.pill,
                    paddingHorizontal: spacing[3],
                  },
                ]}
              >
                <Text
                  maxFontSizeMultiplier={1.4}
                  style={{
                    color: active ? colors.brand.primaryForeground : colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "600",
                  }}
                >
                  {chip.label}
                </Text>
              </Pressable>
            );
          })}
        </ScrollView>
      </View>

      {filteredFilings.length === 0 ? (
        <EmptyState
          title="Không có hồ sơ khớp bộ lọc"
          description="Thay đổi bộ lọc để xem toàn bộ lịch sử công bố và kiểm toán."
          actionLabel="Xem tất cả hồ sơ"
          onAction={() => setFilter("all")}
        />
      ) : (
        <View style={{ gap: spacing[2] }}>
          {filteredFilings.map((filing, idx) => {
            const periodText = filing.period_end_date
              ? formatPeriodLabelVi(filing.period_end_date, filing.period_type ?? periodType)
              : "Kỳ công bố";
            const stmtLabel =
              STATEMENT_TYPE_LABELS_VI[filing.statement_type ?? ""] ?? "Báo cáo tài chính";
            const auditText = formatAuditStatusLabelVi(filing.audit_status);
            const auditColors = resolveAuditBadgeColors(filing.audit_status);
            const opinionText = formatAuditOpinionLabelVi(filing.audit_opinion);
            const isAdverseOpinion = Boolean(
              filing.audit_opinion &&
                ADVERSE_OPINIONS.has(filing.audit_opinion.trim().toUpperCase()),
            );
            const rawRevisionReason = extractNonOriginalRevisionReason(filing.revision_reason);
            const cleanRevisionReason = rawRevisionReason
              ? sanitizeTextVi(rawRevisionReason, "")
              : "";
            const scopeText =
              filing.statement_scope === "CONSOLIDATED" || filing.statement_scope === "SEPARATE"
                ? STATEMENT_SCOPE_LABELS[filing.statement_scope]
                : null;
            const publishedBasisLabel = filing.published_at_basis
              ? PUBLISHED_AT_BASIS_LABELS_VI[filing.published_at_basis]
              : undefined;

            return (
              <Pressable
                key={`${filing.filing_id}-${idx}`}
                testID={`s08-filing-row-${idx}`}
                onPress={() =>
                  onOpenSource({
                    kind: "statement_row",
                    title: `${stmtLabel} · ${periodText}`,
                    ticker,
                    provenance: {
                      primaryLabel: "Trạng thái kiểm toán",
                      primaryValue: auditText,
                      statusLabel: filing.has_restatement ? "Có điều chỉnh hồi tố" : auditText,
                      statusTone: filing.has_restatement || isAdverseOpinion ? "mid" : "low",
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
                      explanationVi: cleanRevisionReason
                        ? `Lý do điều chỉnh: ${cleanRevisionReason}`
                        : opinionText
                          ? `Ý kiến kiểm toán: ${opinionText}`
                          : undefined,
                    },
                  })
                }
                accessibilityRole="button"
                accessibilityLabel={`${stmtLabel} ${periodText} · ${auditText}`}
                style={({ pressed }) => [
                  styles.card,
                  {
                    backgroundColor: pressed
                      ? colors.surface.surfaceHover
                      : colors.surface.surface,
                    borderColor: colors.border.default,
                    borderRadius: radius.lg,
                    padding: spacing.semantic.cardPadding,
                    gap: spacing[2],
                  },
                ]}
              >
                <View style={[styles.filingHeaderRow, { gap: spacing[2] }]}>
                  <View style={styles.flexOne}>
                    <Text
                      style={{
                        color: colors.ink.primary,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.bodyCompact.fontSize,
                        fontWeight: "700",
                      }}
                    >
                      {`${stmtLabel} · ${periodText}`}
                    </Text>
                    <Text
                      selectable
                      style={[
                        TABULAR_NUMS_STYLE,
                        {
                          color: colors.ink.subtle,
                          fontFamily: typography.fontFamily.monoPrimary,
                          fontSize: typography.scale.caption.fontSize,
                          marginTop: 2,
                        },
                      ]}
                    >
                      {sanitizeFilingReference(filing.filing_id, periodText)}
                    </Text>
                  </View>
                  <ChevronRightIcon size={16} color={colors.ink.subtle} />
                </View>

                <View style={[styles.badgesRow, { gap: spacing["1_5"] }]}>
                  <View
                    style={[
                      styles.pillBadge,
                      { backgroundColor: auditColors.bg, borderRadius: radius.sm },
                    ]}
                  >
                    <Text
                      maxFontSizeMultiplier={1.4}
                      style={{
                        color: auditColors.fg,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.caption.fontSize,
                        fontWeight: "600",
                      }}
                    >
                      {auditText}
                    </Text>
                  </View>

                  <View
                    style={[
                      styles.pillBadge,
                      {
                        backgroundColor: colors.surface.surfaceMuted,
                        borderRadius: radius.sm,
                      },
                    ]}
                  >
                    <Text
                      maxFontSizeMultiplier={1.4}
                      style={{
                        color: colors.ink.muted,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.caption.fontSize,
                        fontWeight: "600",
                      }}
                    >
                      {formatTaxonomyLabelVi(filing.taxonomy_version)}
                    </Text>
                  </View>

                  {scopeText ? (
                    <View
                      style={[
                        styles.pillBadge,
                        {
                          backgroundColor: colors.surface.surfaceMuted,
                          borderRadius: radius.sm,
                        },
                      ]}
                    >
                      <Text
                        maxFontSizeMultiplier={1.4}
                        style={{
                          color: colors.ink.muted,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.caption.fontSize,
                        }}
                      >
                        {scopeText}
                      </Text>
                    </View>
                  ) : null}

                  {filing.has_restatement ? (
                    <View
                      testID={`s13-restatement-badge-${idx}`}
                      style={[
                        styles.pillBadge,
                        { backgroundColor: colors.risk.midSoft, borderRadius: radius.sm },
                      ]}
                    >
                      <Text
                        maxFontSizeMultiplier={1.4}
                        style={{
                          color: colors.risk.mid,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.caption.fontSize,
                          fontWeight: "700",
                        }}
                      >
                        {filing.revision_no && filing.revision_no > 1
                          ? `Có điều chỉnh hồi tố (Lần ${formatIntegerVi(filing.revision_no)})`
                          : "Có điều chỉnh hồi tố"}
                      </Text>
                    </View>
                  ) : null}
                </View>

                {opinionText ? (
                  <Text
                    style={{
                      color: isAdverseOpinion ? colors.risk.high : colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: isAdverseOpinion ? "700" : "500",
                    }}
                  >
                    {`Ý kiến kiểm toán: ${opinionText}`}
                  </Text>
                ) : null}

                {cleanRevisionReason ? (
                  <View
                    style={[
                      styles.reasonBox,
                      {
                        backgroundColor: colors.risk.midSoft,
                        borderColor: colors.risk.mid,
                        borderRadius: radius.sm,
                        paddingHorizontal: spacing[2],
                        paddingVertical: spacing["1_5"],
                      },
                    ]}
                  >
                    <Text
                      style={{
                        color: colors.risk.mid,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.caption.fontSize,
                        lineHeight: typography.scale.caption.lineHeight,
                      }}
                    >
                      {`Lý do điều chỉnh: ${cleanRevisionReason}`}
                    </Text>
                  </View>
                ) : null}

                <View
                  style={[
                    styles.metaBox,
                    {
                      backgroundColor: colors.surface.surfaceMuted,
                      borderColor: colors.border.default,
                      borderRadius: radius.md,
                      paddingHorizontal: spacing["2_5"],
                      paddingVertical: spacing[2],
                      gap: 4,
                    },
                  ]}
                >
                  <View style={styles.metaRow}>
                    <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>
                      Ngày công bố
                    </Text>
                    <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
                      {formatDateVi(filing.published_at)}
                    </Text>
                  </View>
                  <View style={styles.metaRow}>
                    <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>
                      Hiệu lực PIT
                    </Text>
                    <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
                      {formatDateVi(filing.effective_available_at)}
                    </Text>
                  </View>
                  <View style={styles.metaRow}>
                    <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>
                      Nguồn công bố
                    </Text>
                    <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, textAlign: "right", flexShrink: 1 }}>
                      {publishedBasisLabel
                        ? `${formatSourceProviderLabelVi(filing.source_provider)} · ${publishedBasisLabel}`
                        : formatSourceProviderLabelVi(filing.source_provider)}
                    </Text>
                  </View>
                </View>
              </Pressable>
            );
          })}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  sectionHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  filterChip: {
    minHeight: 32,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  filingHeaderRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
  },
  badgesRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
  },
  pillBadge: {
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderCurve: "continuous",
  },
  reasonBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  metaBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  metaRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
});
