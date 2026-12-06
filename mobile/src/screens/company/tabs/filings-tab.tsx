import React, { useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";

import type {
  BenchmarkSummaryItem,
  CompanyFilingItem,
  SourceDrawerRequest,
} from "@/api/queries/company";
import type { RatioDictionaryItem } from "@/api/queries/private-b2b-ops";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  DENOMINATOR_MODE_LABELS_VI,
  PUBLISHED_AT_BASIS_LABELS_VI,
  RATIO_LINEAGE_CATALOG,
  RATIO_LINEAGE_CATALOG_KEYS,
  STATEMENT_TYPE_LABELS_VI,
  formatAuditOpinionLabelVi,
  formatAuditStatusLabelVi,
  formatFormulaVi,
  formatSourceProviderLabelVi,
  formatTaxonomyLabelVi,
  isCatalogRatioName,
  sanitizeFilingReference,
  type CatalogRatioName,
} from "@/compliance/ratio-lineage-catalog";
import {
  ChevronRightIcon,
  CloseIcon,
  EmptyState,
  ErrorRetry,
  FileCheckIcon,
  SearchIcon,
  SkeletonShimmer,
} from "@/components";
import { STATEMENT_SCOPE_LABELS, type PeriodType } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatIntegerVi,
  formatPeriodLabelVi,
  formatRatioByTypeVi,
  normalizeSearchText,
} from "@/utils/format-vn";
import { extractNonOriginalRevisionReason } from "../company-dossier-utils";

export type DictionaryRatioItem = RatioDictionaryItem;

type FilingsSectionMode = "filings" | "formulas";
type FilingsFilter = "all" | "audited" | "restated";

export interface FilingsTabProps {
  readonly ticker: string;
  readonly periodType: PeriodType;
  readonly filings: readonly CompanyFilingItem[];
  readonly dictionaryRatios?: readonly DictionaryRatioItem[];
  readonly summaryItems?: readonly BenchmarkSummaryItem[];
  readonly onOpenRatioSource?: (metricName: string, title: string, value: number | null) => void;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly errorMessage?: string;
  readonly onRetry: () => void;
  readonly onOpenSource: (request: SourceDrawerRequest) => void;
}

const ADVERSE_OPINIONS = new Set(["QUALIFIED", "EXCEPT_FOR", "ADVERSE", "DISCLAIMER"]);

const CATEGORY_LABELS_VI: Record<string, string> = {
  PROFITABILITY: "Sinh lời",
  LIQUIDITY: "Thanh khoản",
  LEVERAGE: "An toàn nợ",
  EFFICIENCY: "Hiệu quả",
  CASH_FLOW: "Dòng tiền",
  GROWTH: "Tăng trưởng",
  FORENSIC: "Chất lượng LN",
};

interface FormulaDirectoryEntry {
  readonly ratioName: CatalogRatioName;
  readonly displayNameVn: string;
  readonly categoryLabel: string;
  readonly formulaVi: string;
  readonly formatType: string;
  readonly latestValue: number | null;
}

export function FilingsTab({
  ticker,
  periodType,
  filings,
  dictionaryRatios = [],
  summaryItems = [],
  onOpenRatioSource,
  isLoading,
  isError,
  errorMessage,
  onRetry,
  onOpenSource,
}: FilingsTabProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [sectionMode, setSectionMode] = useState<FilingsSectionMode>("filings");
  const [filter, setFilter] = useState<FilingsFilter>("all");
  const [formulaSearch, setFormulaSearch] = useState("");

  const txt = useMemo(
    () => ({
      section: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "600" as const },
      body: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize },
      bodySemi: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, fontWeight: "600" as const },
      bodyBold: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, fontWeight: "700" as const },
      cap: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize },
      capSemi: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" as const },
      capBold: { fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" as const },
      monoCap: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize },
      monoCell: { ...TABULAR_NUMS_STYLE, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoCell.fontSize, fontWeight: "700" as const },
    }),
    [typography],
  );

  const cardSurface = useMemo(
    () => [
      styles.card,
      {
        backgroundColor: colors.surface.surface,
        borderColor: colors.border.default,
        borderRadius: radius.lg,
        padding: spacing.semantic.cardPadding,
        gap: spacing[2],
      },
    ],
    [colors, radius.lg, spacing],
  );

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

  const restatedCount = useMemo(() => sortedFilings.filter((f) => f.has_restatement).length, [sortedFilings]);

  const filteredFilings = useMemo(() => {
    if (filter === "audited") return sortedFilings.filter((f) => f.audit_status?.toUpperCase() === "AUDITED");
    if (filter === "restated") return sortedFilings.filter((f) => f.has_restatement);
    return sortedFilings;
  }, [filter, sortedFilings]);

  const summaryByMetric = useMemo(() => {
    const map = new Map<string, BenchmarkSummaryItem>();
    for (const item of summaryItems) map.set(item.metric_name, item);
    return map;
  }, [summaryItems]);

  const formulaEntries = useMemo<readonly FormulaDirectoryEntry[]>(() => {
    if (dictionaryRatios.length > 0) {
      return dictionaryRatios
        .filter((r) => isCatalogRatioName(r.ratio_name))
        .map((r) => {
          const rawVal = summaryByMetric.get(r.ratio_name)?.company_value;
          return {
            ratioName: r.ratio_name,
            displayNameVn: sanitizeTextVi(r.display_name_vn, RATIO_LINEAGE_CATALOG[r.ratio_name].labelVi),
            categoryLabel: CATEGORY_LABELS_VI[r.category] ?? "Chỉ số tài chính",
            formulaVi: formatFormulaVi(r.formula_display),
            formatType: r.format_type,
            latestValue: typeof rawVal === "number" && Number.isFinite(rawVal) ? rawVal : null,
          };
        });
    }
    return RATIO_LINEAGE_CATALOG_KEYS.map((key) => {
      const meta = RATIO_LINEAGE_CATALOG[key];
      const summaryMatch = summaryByMetric.get(key);
      const rawVal = summaryMatch?.company_value;
      return {
        ratioName: key,
        displayNameVn: summaryMatch ? sanitizeTextVi(summaryMatch.display_name_vn, meta.labelVi) : meta.labelVi,
        categoryLabel: summaryMatch ? CATEGORY_LABELS_VI[summaryMatch.category] ?? "Tỷ số chuẩn hóa" : "Tỷ số chuẩn hóa",
        formulaVi: DENOMINATOR_MODE_LABELS_VI[meta.denominatorMode] ?? "Chuẩn hóa từ BCTC VAS",
        formatType: meta.formatType,
        latestValue: typeof rawVal === "number" && Number.isFinite(rawVal) ? rawVal : null,
      };
    });
  }, [dictionaryRatios, summaryByMetric]);

  const filteredFormulas = useMemo(() => {
    const q = normalizeSearchText(formulaSearch);
    if (!q) return formulaEntries;
    return formulaEntries.filter(
      (e) =>
        normalizeSearchText(e.displayNameVn).includes(q) ||
        normalizeSearchText(e.ratioName).includes(q) ||
        normalizeSearchText(e.formulaVi).includes(q) ||
        normalizeSearchText(e.categoryLabel).includes(q),
    );
  }, [formulaEntries, formulaSearch]);

  const filterChips: readonly { readonly key: FilingsFilter; readonly label: string; readonly testID: string }[] = [
    { key: "all", label: `Tất cả (${formatIntegerVi(sortedFilings.length)})`, testID: "s13-filter-all" },
    { key: "audited", label: "Đã kiểm toán", testID: "s13-filter-audited" },
    { key: "restated", label: `Có hồi tố (${formatIntegerVi(restatedCount)})`, testID: "s13-filter-restated" },
  ];

  const resolveAuditBadgeColors = (auditStatus: string | null | undefined) => {
    const key = auditStatus?.trim().toUpperCase();
    if (key === "AUDITED") return { bg: colors.risk.lowSoft, fg: colors.risk.low };
    if (key === "REVIEWED") return { bg: colors.brand.accentSoft, fg: colors.brand.accentInk };
    return { bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
  };

  const handlePressFormula = (entry: FormulaDirectoryEntry) => {
    if (onOpenRatioSource) {
      onOpenRatioSource(entry.ratioName, entry.displayNameVn, entry.latestValue);
      return;
    }
    onOpenSource({
      kind: "ratio",
      ratioName: entry.ratioName,
      ticker,
      labelVi: entry.displayNameVn,
      displayValue: formatRatioByTypeVi(entry.latestValue, entry.formatType),
      formatType: entry.formatType,
    });
  };

  const modeToggle = (
    <View testID="s13-section-toggle" style={[styles.segmentedRow, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg }]}>
      {(
        [
          { key: "filings", label: "Hồ sơ công bố", a11y: "Xem lịch sử hồ sơ công bố BCTC" },
          { key: "formulas", label: `${formatIntegerVi(formulaEntries.length)} công thức & nguồn`, a11y: `Xem danh mục ${formulaEntries.length} công thức và nguồn` },
        ] as const
      ).map((tab) => {
        const active = sectionMode === tab.key;
        return (
          <Pressable
            key={tab.key}
            testID={`s13-mode-${tab.key}`}
            onPress={() => setSectionMode(tab.key)}
            accessibilityRole="tab"
            accessibilityLabel={tab.a11y}
            accessibilityState={{ selected: active }}
            style={[styles.segmentHalfBtn, { backgroundColor: active ? colors.brand.primary : "transparent", borderRadius: radius.md }]}
          >
            <Text maxFontSizeMultiplier={1.4} style={[txt.capSemi, { color: active ? colors.brand.primaryForeground : colors.ink.muted }]}>
              {tab.label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );

  if (sectionMode === "formulas") {
    return (
      <View testID="s08-filings-panel" style={{ gap: spacing[3] }}>
        {modeToggle}
        <View testID="s13-formulas-card" style={cardSurface}>
          <View style={styles.flexOne}>
            <Text style={[txt.section, { color: colors.ink.primary }]}>
              {`Truy xuất nguồn gốc ${formatIntegerVi(formulaEntries.length)} tỷ số`}
            </Text>
            <Text style={[txt.cap, { color: colors.ink.muted }]}>
              Chạm từng chỉ số để kiểm chứng tử số, mẫu số và mã băm SHA-256
            </Text>
          </View>

          <View style={[styles.searchWrap, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, paddingHorizontal: spacing["2_5"] }]}>
            <SearchIcon size={14} color={colors.ink.subtle} />
            <TextInput
              testID="s13-formula-search-input"
              value={formulaSearch}
              onChangeText={setFormulaSearch}
              placeholder="Lọc theo tên chỉ số hoặc công thức..."
              placeholderTextColor={colors.ink.subtle}
              accessibilityLabel="Tìm kiếm công thức và nguồn tỷ số tài chính"
              style={[styles.searchInput, txt.cap, { color: colors.ink.primary }]}
            />
            {formulaSearch.length > 0 ? (
              <Pressable testID="s13-formula-search-clear" onPress={() => setFormulaSearch("")} hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }} accessibilityRole="button" accessibilityLabel="Xóa từ khóa lọc công thức">
                <CloseIcon size={13} color={colors.ink.subtle} />
              </Pressable>
            ) : null}
          </View>

          {filteredFormulas.length === 0 ? (
            <Text style={[txt.body, { color: colors.ink.muted }]}>Không tìm thấy công thức phù hợp với từ khóa đã nhập.</Text>
          ) : (
            <View style={[styles.groupedBox, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.md }]}>
              {filteredFormulas.map((entry, idx) => {
                const formattedVal = formatRatioByTypeVi(entry.latestValue, entry.formatType);
                return (
                  <Pressable
                    key={entry.ratioName}
                    testID={`s13-formula-row-${entry.ratioName}`}
                    onPress={() => handlePressFormula(entry)}
                    accessibilityRole="button"
                    accessibilityLabel={`Truy nguồn ${entry.displayNameVn}: ${formattedVal}`}
                    style={({ pressed }) => ({
                      backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                      borderBottomColor: colors.border.default,
                      borderBottomWidth: idx === filteredFormulas.length - 1 ? 0 : StyleSheet.hairlineWidth,
                      paddingHorizontal: spacing["2_5"],
                      paddingVertical: spacing[2],
                      gap: 4,
                    })}
                  >
                    <View style={[styles.rowBetween, { gap: spacing[2] }]}>
                      <Text style={[txt.bodySemi, styles.flexOne, { color: colors.ink.primary }]}>{entry.displayNameVn}</Text>
                      <Text selectable style={[txt.monoCell, { color: entry.latestValue !== null ? colors.ink.primary : colors.ink.subtle }]}>{formattedVal}</Text>
                      <ChevronRightIcon size={14} color={colors.ink.subtle} />
                    </View>
                    <View style={[styles.rowBetween, { gap: spacing[2] }]}>
                      <Text numberOfLines={2} style={[txt.cap, styles.flexOne, { color: colors.ink.muted }]}>{entry.formulaVi}</Text>
                      <View style={styles.formulaRightMeta}>
                        <FileCheckIcon size={12} color={colors.brand.accentInk} />
                        <Text style={[txt.capSemi, { color: colors.brand.accentInk }]}>{entry.categoryLabel}</Text>
                      </View>
                    </View>
                  </Pressable>
                );
              })}
            </View>
          )}
        </View>
      </View>
    );
  }

  if (isLoading && sortedFilings.length === 0) {
    return (
      <View testID="s08-filings-panel" style={{ gap: spacing[3] }}>
        {modeToggle}
        <SkeletonShimmer height={140} />
        <SkeletonShimmer height={140} />
      </View>
    );
  }

  if (isError && sortedFilings.length === 0) {
    return (
      <View testID="s08-filings-panel" style={{ gap: spacing[3] }}>
        {modeToggle}
        <ErrorRetry message={errorMessage ?? "Không thể tải danh sách hồ sơ BCTC."} onRetry={onRetry} />
      </View>
    );
  }

  if (sortedFilings.length === 0) {
    return (
      <View testID="s08-filings-panel" style={{ gap: spacing[3] }}>
        {modeToggle}
        <EmptyState title="Chưa có hồ sơ công bố" description="Chưa ghi nhận hồ sơ BCTC nào cho phạm vi báo cáo đã chọn." />
      </View>
    );
  }

  return (
    <View testID="s08-filings-panel" style={{ gap: spacing[3] }}>
      {modeToggle}

      <View testID="s13-filings-summary" style={cardSurface}>
        <View style={[styles.rowBetween, { gap: spacing[2] }]}>
          <Text style={[txt.section, { color: colors.ink.primary, flex: 1 }]}>Lịch sử công bố BCTC &amp; Kiểm toán</Text>
          <Text style={[txt.monoCap, { color: colors.ink.muted, fontWeight: "600" }]}>{`${formatIntegerVi(sortedFilings.length)} hồ sơ`}</Text>
        </View>

        <ScrollView horizontal keyboardShouldPersistTaps="handled" showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: spacing["1_5"] }}>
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
                    backgroundColor: active ? colors.brand.primary : pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted,
                    borderColor: active ? colors.brand.primary : colors.border.default,
                    borderRadius: radius.pill,
                    paddingHorizontal: spacing[3],
                  },
                ]}
              >
                <Text maxFontSizeMultiplier={1.4} style={[txt.capSemi, { color: active ? colors.brand.primaryForeground : colors.ink.primary }]}>{chip.label}</Text>
              </Pressable>
            );
          })}
        </ScrollView>
      </View>

      {filteredFilings.length === 0 ? (
        <EmptyState title="Không có hồ sơ khớp bộ lọc" description="Thay đổi bộ lọc để xem toàn bộ lịch sử công bố và kiểm toán." actionLabel="Xem tất cả hồ sơ" onAction={() => setFilter("all")} />
      ) : (
        <View style={{ gap: spacing[2] }}>
          {filteredFilings.map((filing, idx) => {
            const periodText = filing.period_end_date ? formatPeriodLabelVi(filing.period_end_date, filing.period_type ?? periodType) : "Kỳ công bố";
            const stmtLabel = STATEMENT_TYPE_LABELS_VI[filing.statement_type ?? ""] ?? "Báo cáo tài chính";
            const auditText = formatAuditStatusLabelVi(filing.audit_status);
            const auditColors = resolveAuditBadgeColors(filing.audit_status);
            const opinionText = formatAuditOpinionLabelVi(filing.audit_opinion);
            const isAdverseOpinion = Boolean(filing.audit_opinion && ADVERSE_OPINIONS.has(filing.audit_opinion.trim().toUpperCase()));
            const rawRevisionReason = extractNonOriginalRevisionReason(filing.revision_reason);
            const cleanRevisionReason = rawRevisionReason ? sanitizeTextVi(rawRevisionReason, "") : "";
            const scopeText = filing.statement_scope === "CONSOLIDATED" || filing.statement_scope === "SEPARATE" ? STATEMENT_SCOPE_LABELS[filing.statement_scope] : null;
            const publishedBasisLabel = filing.published_at_basis ? PUBLISHED_AT_BASIS_LABELS_VI[filing.published_at_basis] : undefined;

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
                      explanationVi: cleanRevisionReason ? `Lý do điều chỉnh: ${cleanRevisionReason}` : opinionText ? `Ý kiến kiểm toán: ${opinionText}` : undefined,
                    },
                  })
                }
                accessibilityRole="button"
                accessibilityLabel={`${stmtLabel} ${periodText} · ${auditText}`}
                style={({ pressed }) => [
                  ...cardSurface,
                  { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface },
                ]}
              >
                <View style={[styles.filingHeaderRow, { gap: spacing[2] }]}>
                  <View style={styles.flexOne}>
                    <Text style={[txt.bodyBold, { color: colors.ink.primary }]}>{`${stmtLabel} · ${periodText}`}</Text>
                    <Text selectable style={[txt.monoCap, { color: colors.ink.subtle, marginTop: 2 }]}>{sanitizeFilingReference(filing.filing_id, periodText)}</Text>
                  </View>
                  <ChevronRightIcon size={16} color={colors.ink.subtle} />
                </View>

                <View style={[styles.badgesRow, { gap: spacing["1_5"] }]}>
                  <View style={[styles.pillBadge, { backgroundColor: auditColors.bg, borderRadius: radius.sm }]}>
                    <Text maxFontSizeMultiplier={1.4} style={[txt.capSemi, { color: auditColors.fg }]}>{auditText}</Text>
                  </View>
                  <View style={[styles.pillBadge, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.sm }]}>
                    <Text maxFontSizeMultiplier={1.4} style={[txt.capSemi, { color: colors.ink.muted }]}>{formatTaxonomyLabelVi(filing.taxonomy_version)}</Text>
                  </View>
                  {scopeText ? (
                    <View style={[styles.pillBadge, { backgroundColor: colors.surface.surfaceMuted, borderRadius: radius.sm }]}>
                      <Text maxFontSizeMultiplier={1.4} style={[txt.cap, { color: colors.ink.muted }]}>{scopeText}</Text>
                    </View>
                  ) : null}
                  {filing.has_restatement ? (
                    <View testID={`s13-restatement-badge-${idx}`} style={[styles.pillBadge, { backgroundColor: colors.risk.midSoft, borderRadius: radius.sm }]}>
                      <Text maxFontSizeMultiplier={1.4} style={[txt.capBold, { color: colors.risk.mid }]}>
                        {filing.revision_no && filing.revision_no > 1 ? `Có điều chỉnh hồi tố (Lần ${formatIntegerVi(filing.revision_no)})` : "Có điều chỉnh hồi tố"}
                      </Text>
                    </View>
                  ) : null}
                </View>

                {opinionText ? (
                  <Text style={[txt.cap, { color: isAdverseOpinion ? colors.risk.high : colors.ink.primary, fontWeight: isAdverseOpinion ? "700" : "500" }]}>
                    {`Ý kiến kiểm toán: ${opinionText}`}
                  </Text>
                ) : null}

                {cleanRevisionReason ? (
                  <View style={[styles.reasonBox, { backgroundColor: colors.risk.midSoft, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: spacing["1_5"] }]}>
                    <Text style={[txt.cap, { color: colors.risk.mid, lineHeight: typography.scale.caption.lineHeight }]}>
                      {`Lý do điều chỉnh: ${cleanRevisionReason}`}
                    </Text>
                  </View>
                ) : null}

                <View style={[styles.metaList, { borderTopColor: colors.border.default, paddingTop: spacing[2] }]}>
                  <View style={[styles.metaRow, { borderBottomColor: colors.border.default, paddingBottom: 5 }]}>
                    <Text style={[txt.cap, { color: colors.ink.muted }]}>Ngày công bố</Text>
                    <Text style={[txt.monoCap, { color: colors.ink.primary }]}>{formatDateVi(filing.published_at)}</Text>
                  </View>
                  <View style={[styles.metaRow, { borderBottomColor: colors.border.default, paddingVertical: 5 }]}>
                    <Text style={[txt.cap, { color: colors.ink.muted }]}>Hiệu lực PIT</Text>
                    <Text style={[txt.monoCap, { color: colors.ink.primary }]}>{formatDateVi(filing.effective_available_at)}</Text>
                  </View>
                  <View style={[styles.metaRow, { borderBottomWidth: 0, paddingTop: 5 }]}>
                    <Text style={[txt.cap, { color: colors.ink.muted }]}>Nguồn công bố</Text>
                    <Text style={[txt.cap, { color: colors.ink.primary, textAlign: "right", flexShrink: 1 }]}>
                      {publishedBasisLabel ? `${formatSourceProviderLabelVi(filing.source_provider)} · ${publishedBasisLabel}` : formatSourceProviderLabelVi(filing.source_provider)}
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
  segmentedRow: { flexDirection: "row", borderWidth: 1, padding: 3, gap: 3, borderCurve: "continuous" },
  segmentHalfBtn: { flex: 1, alignItems: "center", justifyContent: "center", paddingVertical: 7, paddingHorizontal: 8 },
  rowBetween: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  searchWrap: { flexDirection: "row", alignItems: "center", gap: 6, borderWidth: 1, minHeight: 36, borderCurve: "continuous" },
  searchInput: { flex: 1, paddingVertical: 5 },
  groupedBox: { borderCurve: "continuous", overflow: "hidden" },
  formulaRightMeta: { flexDirection: "row", alignItems: "center", gap: 4 },
  filterChip: { minHeight: 32, borderWidth: 1, alignItems: "center", justifyContent: "center" },
  filingHeaderRow: { flexDirection: "row", alignItems: "flex-start", justifyContent: "space-between" },
  badgesRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  pillBadge: { paddingHorizontal: 8, paddingVertical: 3, borderCurve: "continuous" },
  reasonBox: { borderCurve: "continuous" },
  metaList: { borderTopWidth: StyleSheet.hairlineWidth },
  metaRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8, borderBottomWidth: StyleSheet.hairlineWidth },
});
