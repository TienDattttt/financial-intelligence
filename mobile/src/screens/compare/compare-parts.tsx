import React from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";

import type { BenchmarkSummaryItem, SuggestedPeerItem } from "@/api/queries/company";
import type { IssuerItem } from "@/api/queries/meta-and-issuers";
import { MAX_COMPARE_TICKERS, type CompareCompanyBundle } from "@/api/queries/pro-analytics";
import { formatNegativeEquityLabel, sanitizeTextVi } from "@/compliance/legal";
import { RATIO_LINEAGE_CATALOG, isCatalogRatioName } from "@/compliance/ratio-lineage-catalog";
import { Button, CloseIcon, RiskTierBadge, ShieldLockIcon } from "@/components";
import { SparklineSvg } from "@/components/charts/sparkline-svg";
import { resolveRiskTierMeta } from "@/components/risk-tier-badge";
import {
  isExcludedCorporateEntity,
  resolveRatioFlag,
  selectActiveRedFlags,
  selectLatestMlScore,
  selectLatestRatioRow,
} from "@/screens/company/company-dossier-utils";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatNumberVi,
  formatPercentVi,
  formatRatioByTypeVi,
} from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";

export type CompareCategoryTab = "all" | "quant" | "profitability" | "leverage" | "cashflow";
export type CompareMatrixMode = "VALUE" | "PERCENTILE";

export interface CompareMatrixRow {
  readonly id: string;
  readonly kind: "quant" | "ratio";
  readonly category: Exclude<CompareCategoryTab, "all">;
  readonly label: string;
  readonly formatType: string;
  readonly direction: "HIGHER_IS_BETTER" | "LOWER_IS_BETTER" | "NEUTRAL";
}

export const COMPARE_CATEGORY_OPTIONS: readonly { readonly key: CompareCategoryTab; readonly label: string }[] = [
  { key: "quant", label: "Định lượng" },
  { key: "profitability", label: "Sinh lời" },
  { key: "leverage", label: "Đòn bẩy" },
  { key: "cashflow", label: "Dòng tiền" },
  { key: "all", label: "Tất cả" },
];

const QUANT_ROWS: readonly CompareMatrixRow[] = [
  { id: "risk_tier", kind: "quant", category: "quant", label: "Nhóm rủi ro (R1–R5)", formatType: "TEXT", direction: "NEUTRAL" },
  { id: "risk_top_pct", kind: "quant", category: "quant", label: "Vị thế cùng kỳ (Top %)", formatType: "PERCENT", direction: "LOWER_IS_BETTER" },
  { id: "calibrated_distress_prob", kind: "quant", category: "quant", label: "1Y PD & × nền TT", formatType: "PERCENT", direction: "LOWER_IS_BETTER" },
  { id: "altman_z_double_prime", kind: "quant", category: "quant", label: "Altman Z″", formatType: "NUMBER", direction: "HIGHER_IS_BETTER" },
  { id: "altman_em_score", kind: "quant", category: "quant", label: "Altman EM", formatType: "NUMBER", direction: "HIGHER_IS_BETTER" },
  { id: "beneish_m8_score", kind: "quant", category: "quant", label: "Beneish M-Score", formatType: "NUMBER", direction: "LOWER_IS_BETTER" },
  { id: "piotroski_f_score", kind: "quant", category: "quant", label: "Piotroski F-Score", formatType: "SCORE_9", direction: "HIGHER_IS_BETTER" },
  { id: "red_flags", kind: "quant", category: "quant", label: "Cờ đỏ cảnh báo", formatType: "INTEGER", direction: "LOWER_IS_BETTER" },
];

const FALLBACK_CORE_RATIOS: readonly {
  readonly metric: string;
  readonly label: string;
  readonly category: Exclude<CompareCategoryTab, "all" | "quant">;
  readonly formatType: string;
  readonly direction: "HIGHER_IS_BETTER" | "LOWER_IS_BETTER";
}[] = [
  { metric: "roe_total", label: "ROE Tổng", category: "profitability", formatType: "PERCENT", direction: "HIGHER_IS_BETTER" },
  { metric: "roa", label: "ROA", category: "profitability", formatType: "PERCENT", direction: "HIGHER_IS_BETTER" },
  { metric: "gross_margin", label: "Biên lợi nhuận gộp", category: "profitability", formatType: "PERCENT", direction: "HIGHER_IS_BETTER" },
  { metric: "ebit_margin", label: "Biên EBIT", category: "profitability", formatType: "PERCENT", direction: "HIGHER_IS_BETTER" },
  { metric: "debt_to_equity", label: "Nợ vay / VCSH", category: "leverage", formatType: "MULTIPLE", direction: "LOWER_IS_BETTER" },
  { metric: "current_ratio", label: "Thanh toán hiện hành", category: "leverage", formatType: "MULTIPLE", direction: "HIGHER_IS_BETTER" },
  { metric: "interest_coverage", label: "Khả năng trả lãi (ICR)", category: "leverage", formatType: "MULTIPLE", direction: "HIGHER_IS_BETTER" },
  { metric: "ocf_to_net_income", label: "CFO / LNST", category: "cashflow", formatType: "MULTIPLE", direction: "HIGHER_IS_BETTER" },
];

function mapBenchmarkCategory(cat: BenchmarkSummaryItem["category"]): Exclude<CompareCategoryTab, "all" | "quant"> {
  if (cat === "PROFITABILITY" || cat === "GROWTH") return "profitability";
  if (cat === "LEVERAGE" || cat === "LIQUIDITY") return "leverage";
  return "cashflow";
}

export function buildCompareMatrixRows(entries: readonly CompareCompanyBundle[]): CompareMatrixRow[] {
  const ratioMap = new Map<string, CompareMatrixRow>();
  for (const fallback of FALLBACK_CORE_RATIOS) {
    ratioMap.set(fallback.metric, {
      id: fallback.metric,
      kind: "ratio",
      category: fallback.category,
      label: fallback.label,
      formatType: fallback.formatType,
      direction: fallback.direction,
    });
  }
  for (const entry of entries) {
    const items = entry.summaryQuery.data?.items ?? [];
    for (const item of items) {
      const cat = mapBenchmarkCategory(item.category);
      const label = sanitizeTextVi(
        item.display_name_vn,
        isCatalogRatioName(item.metric_name) ? RATIO_LINEAGE_CATALOG[item.metric_name].labelVi : item.metric_name,
      );
      ratioMap.set(item.metric_name, {
        id: item.metric_name,
        kind: "ratio",
        category: cat,
        label,
        formatType: item.format_type,
        direction: item.direction,
      });
    }
  }
  return [...QUANT_ROWS, ...Array.from(ratioMap.values())];
}

function resolveTopPercentValue(pct: number | null | undefined): number | null {
  if (typeof pct !== "number" || !Number.isFinite(pct)) return null;
  return Math.max(0.1, 100 - Math.min(100, Math.max(0, pct)));
}

export interface EvaluatedCompareCell {
  readonly text: string;
  readonly numeric: number | null;
  readonly riskTier?: string | null;
  readonly subText?: string | null;
  readonly isRedFlagWarn?: boolean;
  readonly excluded?: boolean;
}

export function evaluateCompareCell(
  row: CompareMatrixRow,
  bundle: CompareCompanyBundle,
  periodEndDate: string | null,
  mode: CompareMatrixMode,
): EvaluatedCompareCell {
  const profile = bundle.profileQuery.data;
  if (isExcludedCorporateEntity(bundle.ticker, profile)) {
    return { text: "Ngoài phạm vi", numeric: null, excluded: true };
  }
  if (!profile) {
    return { text: bundle.profileQuery.isLoading ? "…" : "—", numeric: null };
  }

  if (row.kind === "quant") {
    const ml = selectLatestMlScore(profile.ml_scores, periodEndDate);
    switch (row.id) {
      case "risk_tier": {
        const meta = resolveRiskTierMeta(ml?.risk_tier);
        return { text: meta.code === "—" ? "—" : `${meta.code} · ${meta.shortLabel}`, numeric: null, riskTier: ml?.risk_tier };
      }
      case "risk_top_pct": {
        const topPct = resolveTopPercentValue(ml?.risk_market_percentile);
        if (topPct === null) return { text: "—", numeric: null };
        const label =
          topPct > 50
            ? `An toàn ${formatNumberVi(Math.min(99.9, topPct), topPct > 90 ? 1 : 0)}%`
            : `Top ${formatNumberVi(topPct, topPct < 10 ? 1 : 0)}%`;
        return { text: label, numeric: topPct };
      }
      case "calibrated_distress_prob": {
        const pd = typeof ml?.calibrated_distress_prob === "number" && Number.isFinite(ml.calibrated_distress_prob)
          ? ml.calibrated_distress_prob
          : null;
        const lift = typeof ml?.relative_risk_lift === "number" && Number.isFinite(ml.relative_risk_lift)
          ? `${formatNumberVi(ml.relative_risk_lift, 1)}× nền`
          : null;
        return { text: formatPercentVi(pd, { decimals: 1 }), numeric: pd, subText: lift };
      }
      case "altman_z_double_prime": {
        const v = typeof ml?.altman_z_double_prime === "number" && Number.isFinite(ml.altman_z_double_prime) ? ml.altman_z_double_prime : null;
        return { text: formatNumberVi(v, 2), numeric: v };
      }
      case "altman_em_score": {
        const v = typeof ml?.altman_em_score === "number" && Number.isFinite(ml.altman_em_score) ? ml.altman_em_score : null;
        return { text: formatNumberVi(v, 2), numeric: v };
      }
      case "beneish_m8_score": {
        const v = typeof ml?.beneish_m8_score === "number" && Number.isFinite(ml.beneish_m8_score) ? ml.beneish_m8_score : null;
        return { text: formatNumberVi(v, 2), numeric: v };
      }
      case "piotroski_f_score": {
        const v = typeof ml?.piotroski_f_score === "number" && Number.isFinite(ml.piotroski_f_score) ? ml.piotroski_f_score : null;
        return { text: v !== null ? `${formatIntegerVi(v)}/9` : "—", numeric: v };
      }
      case "red_flags": {
        const cnt = selectActiveRedFlags(profile.red_flags, periodEndDate).length;
        return { text: `${formatIntegerVi(cnt)} cờ`, numeric: cnt, isRedFlagWarn: cnt >= 2 };
      }
      default:
        return { text: "—", numeric: null };
    }
  }

  const latestRow = selectLatestRatioRow(profile.ratios_table, periodEndDate);
  const summaryItem = bundle.summaryQuery.data?.items.find((it) => it.metric_name === row.id);
  const negLabel = formatNegativeEquityLabel(resolveRatioFlag(latestRow, row.id));

  if (mode === "PERCENTILE") {
    const pRank =
      typeof summaryItem?.percentile_rank === "number" && Number.isFinite(summaryItem.percentile_rank)
        ? summaryItem.percentile_rank
        : null;
    if (negLabel && pRank === null) return { text: negLabel, numeric: null };
    return { text: pRank !== null ? `${formatIntegerVi(pRank)}%` : "—", numeric: pRank };
  }

  if (negLabel) return { text: negLabel, numeric: null };

  const rawFromTable = latestRow ? latestRow[row.id] : null;
  const valFromTable = typeof rawFromTable === "number" && Number.isFinite(rawFromTable) ? rawFromTable : null;
  const valFromSummary =
    typeof summaryItem?.company_value === "number" && Number.isFinite(summaryItem.company_value)
      ? summaryItem.company_value
      : null;
  const resolved = valFromTable ?? valFromSummary;
  return {
    text: formatRatioByTypeVi(resolved, summaryItem?.format_type ?? row.formatType),
    numeric: resolved,
  };
}

export function ExcludedIssuersNotice({ excludedTickers }: { readonly excludedTickers: readonly string[] }): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();
  if (excludedTickers.length === 0) return null;
  return (
    <View
      testID="s19-excluded-notice"
      accessibilityRole="alert"
      style={[styles.noticeBox, { backgroundColor: colors.risk.midSoft, borderColor: colors.risk.mid, borderRadius: radius.md, padding: spacing[3], gap: spacing[2] }]}
    >
      <ShieldLockIcon size={18} color={colors.risk.mid} />
      <View style={styles.flexOne}>
        <Text style={{ color: colors.risk.mid, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }}>
          {`${excludedTickers.join(", ")} thuộc nhóm định chế tài chính`}
        </Text>
        <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, lineHeight: typography.scale.caption.lineHeight, marginTop: 2 }}>
          Ngân hàng, Chứng khoán và Bảo hiểm được loại trừ khỏi bộ tỷ số VAS phi tài chính để tránh sai lệch cấu trúc báo cáo.
        </Text>
      </View>
    </View>
  );
}

export function CompareSelectionCard({
  selectedTickers,
  seriesColors,
  tickerInput,
  onChangeTickerInput,
  onAddTicker,
  onRemoveTicker,
  onOpenCompany,
  onAutoFillPeers,
  canAutoFillPeers,
  searchResults,
  suggestedPeers,
}: {
  readonly selectedTickers: readonly string[];
  readonly seriesColors: readonly string[];
  readonly tickerInput: string;
  readonly onChangeTickerInput: (next: string) => void;
  readonly onAddTicker: (ticker: string) => void;
  readonly onRemoveTicker: (ticker: string) => void;
  readonly onOpenCompany: (ticker: string) => void;
  readonly onAutoFillPeers: () => void;
  readonly canAutoFillPeers: boolean;
  readonly searchResults: readonly IssuerItem[];
  readonly suggestedPeers: readonly SuggestedPeerItem[];
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const availablePeers = suggestedPeers.filter((peer) => !selectedTickers.includes(peer.ticker));
  const captionSize = typography.scale.caption.fontSize;

  return (
    <View
      style={[
        styles.card,
        { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing[3], gap: spacing[2] },
      ]}
    >
      <View style={[styles.headerRow, { gap: spacing[2] }]}>
        <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.cardTitle.fontSize, fontWeight: "700", flex: 1 }}>
          Danh sách đối chiếu (2–5 mã)
        </Text>
        <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" }]}>
          {`${selectedTickers.length}/${MAX_COMPARE_TICKERS}`}
        </Text>
      </View>

      {selectedTickers.length > 0 ? (
        <ScrollView testID="s19-selected-tickers" horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: spacing["1_5"] }}>
          {selectedTickers.map((ticker, idx) => {
            const dotColor = seriesColors[idx % seriesColors.length];
            return (
              <View
                key={ticker}
                testID={`s19-chip-${ticker}`}
                style={[
                  styles.tickerChip,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: dotColor,
                    borderRadius: radius.pill,
                    paddingLeft: spacing[2],
                    paddingRight: spacing["1_5"],
                    gap: spacing[1],
                  },
                ]}
              >
                <View style={[styles.seriesDot, { backgroundColor: dotColor, borderRadius: radius.pill }]} />
                <Pressable
                  onPress={() => onOpenCompany(ticker)}
                  accessibilityRole="button"
                  accessibilityLabel={`Mở hồ sơ ${ticker}`}
                  style={styles.chipLabelBtn}
                >
                  <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }]}>
                    {ticker}
                  </Text>
                </Pressable>
                <Pressable
                  testID={`s19-remove-${ticker}`}
                  onPress={() => onRemoveTicker(ticker)}
                  hitSlop={10}
                  accessibilityRole="button"
                  accessibilityLabel={`Xóa ${ticker} khỏi danh sách so sánh`}
                  style={styles.chipRemoveBtn}
                >
                  <CloseIcon size={13} color={colors.ink.muted} />
                </Pressable>
              </View>
            );
          })}
        </ScrollView>
      ) : null}

      <View style={[styles.addRow, { gap: spacing[2] }]}>
        <TextInput
          testID="s19-add-ticker-input"
          value={tickerInput}
          onChangeText={onChangeTickerInput}
          onSubmitEditing={() => onAddTicker(tickerInput)}
          placeholder="Thêm mã CK (VD: HPG, FPT, VNM)"
          placeholderTextColor={colors.ink.subtle}
          autoCapitalize="characters"
          autoCorrect={false}
          returnKeyType="done"
          accessibilityLabel="Nhập mã chứng khoán để thêm vào bảng so sánh"
          style={[
            styles.addInput,
            TABULAR_NUMS_STYLE,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderColor: colors.border.strong,
              borderRadius: radius.md,
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              paddingHorizontal: spacing[3],
            },
          ]}
        />
        <Button
          testID="s19-add-ticker-btn"
          title="Thêm"
          variant="primary"
          size="sm"
          disabled={!tickerInput.trim()}
          onPress={() => onAddTicker(tickerInput)}
        />
      </View>

      {tickerInput.trim().length > 0 && searchResults.length > 0 ? (
        <ScrollView horizontal keyboardShouldPersistTaps="handled" showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: spacing["1_5"] }}>
          {searchResults
            .filter((item) => !selectedTickers.includes(item.ticker))
            .slice(0, 6)
            .map((item) => (
              <Pressable
                key={item.issuer_id || item.ticker}
                testID={`s19-search-add-${item.ticker}`}
                onPress={() => onAddTicker(item.ticker)}
                accessibilityRole="button"
                accessibilityLabel={`Thêm ${item.ticker} vào bảng so sánh`}
                style={[styles.peerChip, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.strong, borderRadius: radius.md, paddingHorizontal: spacing["2_5"], paddingVertical: spacing[1] }]}
              >
                <Text style={[TABULAR_NUMS_STYLE, { color: colors.brand.accentInk, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" }]}>
                  {`+ ${item.ticker}`}
                </Text>
              </Pressable>
            ))}
        </ScrollView>
      ) : null}

      {availablePeers.length > 0 || canAutoFillPeers ? (
        <View testID="s19-suggested-peers" style={{ gap: spacing["1_5"] }}>
          <View style={[styles.headerRow, { gap: spacing[2] }]}>
            <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "600", flex: 1 }}>
              Đối thủ cùng ngành
            </Text>
            {canAutoFillPeers ? (
              <Pressable
                testID="s19-autofill-peers-btn"
                onPress={onAutoFillPeers}
                accessibilityRole="button"
                accessibilityLabel="Gợi ý 4 đối thủ cùng ngành"
                style={({ pressed }) => [
                  styles.autoFillBtn,
                  {
                    backgroundColor: pressed ? colors.surface.surfaceHover : colors.brand.accentSoft,
                    borderColor: colors.brand.accentInk,
                    borderRadius: radius.pill,
                    paddingHorizontal: spacing["2_5"],
                    paddingVertical: 4,
                  },
                ]}
              >
                <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700" }}>
                  Gợi ý 4 đối thủ cùng ngành
                </Text>
              </Pressable>
            ) : null}
          </View>
          {availablePeers.length > 0 ? (
            <ScrollView horizontal keyboardShouldPersistTaps="handled" showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: spacing["1_5"] }}>
              {availablePeers.slice(0, 6).map((peer) => (
                <Pressable
                  key={peer.issuer_id || peer.ticker}
                  testID={`s19-peer-add-${peer.ticker}`}
                  onPress={() => onAddTicker(peer.ticker)}
                  accessibilityRole="button"
                  accessibilityLabel={`Thêm ${peer.ticker} (${sanitizeTextVi(peer.company_name_vn, peer.ticker)}) vào so sánh`}
                  style={({ pressed }) => [
                    styles.peerChip,
                    {
                      backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted,
                      borderColor: colors.border.default,
                      borderRadius: radius.md,
                      paddingHorizontal: spacing["2_5"],
                      paddingVertical: spacing[1],
                      gap: 4,
                    },
                  ]}
                >
                  <Text style={[TABULAR_NUMS_STYLE, { color: colors.brand.accentInk, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" }]}>
                    {`+ ${peer.ticker}`}
                  </Text>
                  <Text numberOfLines={1} style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, maxWidth: 100 }}>
                    {sanitizeTextVi(peer.company_name_vn, peer.ticker)}
                  </Text>
                </Pressable>
              ))}
            </ScrollView>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

export function CompareMatrixSection({
  entries,
  rows,
  seriesColors,
  periodEndDate,
  category,
  onChangeCategory,
  mode,
  onChangeMode,
  onPressRow,
  onOpenCompany,
}: {
  readonly entries: readonly CompareCompanyBundle[];
  readonly rows: readonly CompareMatrixRow[];
  readonly seriesColors: readonly string[];
  readonly periodEndDate: string | null;
  readonly category: CompareCategoryTab;
  readonly onChangeCategory: (next: CompareCategoryTab) => void;
  readonly mode: CompareMatrixMode;
  readonly onChangeMode: (next: CompareMatrixMode) => void;
  readonly onPressRow: (row: CompareMatrixRow) => void;
  readonly onOpenCompany: (ticker: string) => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const visibleRows = category === "all" ? rows : rows.filter((r) => r.category === category);
  const colWidth = entries.length <= 2 ? 104 : entries.length === 3 ? 86 : 84;
  const labelWidth = entries.length <= 2 ? 142 : 124;
  const captionSize = typography.scale.caption.fontSize;

  return (
    <View testID="s19-compare-table" style={{ gap: spacing[2] }}>
      <View style={[styles.headerRow, { gap: spacing[2] }]}>
        <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700", flex: 1 }}>
          Ma trận chỉ tiêu ({visibleRows.length})
        </Text>
        <View style={[styles.modeToggleWrap, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: 2 }]}>
          {(["VALUE", "PERCENTILE"] as const).map((m) => {
            const active = mode === m;
            return (
              <Pressable
                key={m}
                testID={m === "VALUE" ? "s19-matrix-mode-value" : "s19-matrix-mode-percentile"}
                onPress={() => {
                  if (!active) {
                    void triggerFilterToggleHaptic();
                    onChangeMode(m);
                  }
                }}
                accessibilityRole="tab"
                accessibilityLabel={m === "VALUE" ? "Hiển thị giá trị tuyệt đối" : "Hiển thị phân vị ngành phần trăm"}
                accessibilityState={{ selected: active }}
                style={[
                  styles.modePill,
                  {
                    backgroundColor: active ? colors.brand.primary : "transparent",
                    borderRadius: radius.sm,
                    paddingHorizontal: spacing[2],
                  },
                ]}
              >
                <Text style={{ color: active ? colors.brand.primaryForeground : colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700" }}>
                  {m === "VALUE" ? "Giá trị" : "Phân vị %"}
                </Text>
              </Pressable>
            );
          })}
        </View>
      </View>

      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: spacing["1_5"] }}>
        {COMPARE_CATEGORY_OPTIONS.map((opt) => {
          const active = opt.key === category;
          return (
            <Pressable
              key={opt.key}
              testID={`s19-cat-${opt.key}`}
              onPress={() => {
                if (!active) {
                  void triggerFilterToggleHaptic();
                  onChangeCategory(opt.key);
                }
              }}
              accessibilityRole="tab"
              accessibilityLabel={`Lọc nhóm chỉ tiêu ${opt.label}`}
              accessibilityState={{ selected: active }}
              style={[
                styles.catPill,
                {
                  backgroundColor: active ? colors.brand.accentSoft : colors.surface.surface,
                  borderColor: active ? colors.brand.accentInk : colors.border.default,
                  borderRadius: radius.pill,
                  paddingHorizontal: spacing["2_5"],
                },
              ]}
            >
              <Text style={{ color: active ? colors.brand.accentInk : colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: active ? "700" : "600" }}>
                {opt.label}
              </Text>
            </Pressable>
          );
        })}
      </ScrollView>

      <View style={[styles.matrixSurface, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg }]}>
        <ScrollView horizontal showsHorizontalScrollIndicator={entries.length > 3}>
          <View>
            <View style={[styles.matrixHeaderRow, { backgroundColor: colors.surface.surfaceMuted, borderBottomColor: colors.border.default }]}>
              <View style={[styles.labelCell, { width: labelWidth, paddingHorizontal: spacing["2_5"], paddingVertical: spacing[2] }]}>
                <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700" }}>
                  Chỉ tiêu · Chạm xem chi tiết
                </Text>
              </View>
              {entries.map((entry, idx) => {
                const dotColor = seriesColors[idx % seriesColors.length];
                return (
                  <Pressable
                    key={entry.ticker}
                    onPress={() => onOpenCompany(entry.ticker)}
                    accessibilityRole="button"
                    accessibilityLabel={`Mở hồ sơ doanh nghiệp ${entry.ticker}`}
                    style={[styles.valueCell, { width: colWidth, paddingHorizontal: spacing[2], paddingVertical: spacing[2] }]}
                  >
                    <View style={styles.headerTickerRow}>
                      <View style={[styles.seriesDotSmall, { backgroundColor: dotColor, borderRadius: radius.pill }]} />
                      <Text style={[TABULAR_NUMS_STYLE, { color: colors.brand.accentInk, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }]}>
                        {entry.ticker}
                      </Text>
                    </View>
                  </Pressable>
                );
              })}
            </View>

            {visibleRows.map((row, rIdx) => {
              const cells = entries.map((entry) => evaluateCompareCell(row, entry, periodEndDate, mode));
              const validNums = cells.map((c) => c.numeric).filter((v): v is number => v !== null);
              const canRank = row.direction !== "NEUTRAL" && validNums.length >= 2;
              const maxVal = canRank ? Math.max(...validNums) : null;
              const minVal = canRank ? Math.min(...validNums) : null;
              const hasSpread = maxVal !== null && minVal !== null && maxVal !== minVal;

              return (
                <Pressable
                  key={row.id}
                  testID={`s19-row-${row.id}`}
                  onPress={() => onPressRow(row)}
                  accessibilityRole="button"
                  accessibilityLabel={`Xem xu hướng và phân vị ngành cho chỉ tiêu ${row.label}`}
                  style={({ pressed }) => [
                    styles.matrixRow,
                    {
                      backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
                      borderBottomColor: colors.border.default,
                      borderBottomWidth: rIdx === visibleRows.length - 1 ? 0 : StyleSheet.hairlineWidth,
                    },
                  ]}
                >
                  <View style={[styles.labelCell, { width: labelWidth, paddingHorizontal: spacing["2_5"], paddingVertical: spacing[2] }]}>
                    <Text numberOfLines={2} style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, lineHeight: typography.scale.caption.lineHeight, fontWeight: row.kind === "quant" ? "600" : "500" }}>
                      {row.label}
                    </Text>
                  </View>

                  {cells.map((cell, cIdx) => {
                    const isBest =
                      hasSpread &&
                      cell.numeric !== null &&
                      ((row.direction === "HIGHER_IS_BETTER" && cell.numeric === maxVal) ||
                        (row.direction === "LOWER_IS_BETTER" && cell.numeric === minVal));
                    const isWorst =
                      hasSpread &&
                      cell.numeric !== null &&
                      ((row.direction === "HIGHER_IS_BETTER" && cell.numeric === minVal) ||
                        (row.direction === "LOWER_IS_BETTER" && cell.numeric === maxVal));

                    const cellBg = isBest ? colors.risk.lowSoft : isWorst ? colors.risk.highSoft : "transparent";
                    const textColor = cell.isRedFlagWarn
                      ? colors.risk.high
                      : isBest
                        ? colors.risk.low
                        : isWorst
                          ? colors.risk.high
                          : cell.excluded
                            ? colors.ink.subtle
                            : colors.ink.primary;

                    return (
                      <View
                        key={entries[cIdx]?.ticker ?? String(cIdx)}
                        style={[styles.valueCell, { width: colWidth, backgroundColor: cellBg, paddingHorizontal: spacing[2], paddingVertical: spacing[2] }]}
                      >
                        {row.id === "risk_tier" && !cell.excluded && cell.riskTier ? (
                          <RiskTierBadge tier={cell.riskTier} compact />
                        ) : (
                          <>
                            <Text
                              numberOfLines={1}
                              style={[
                                TABULAR_NUMS_STYLE,
                                {
                                  color: textColor,
                                  fontFamily: typography.fontFamily.monoPrimary,
                                  fontSize: captionSize,
                                  fontWeight: isBest || cell.isRedFlagWarn ? "700" : "500",
                                  textAlign: "right",
                                },
                              ]}
                            >
                              {cell.text}
                            </Text>
                            {cell.subText ? (
                              <Text
                                numberOfLines={1}
                                style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.tabLabel.fontSize, textAlign: "right" }]}
                              >
                                {cell.subText}
                              </Text>
                            ) : null}
                          </>
                        )}
                      </View>
                    );
                  })}
                </Pressable>
              );
            })}
          </View>
        </ScrollView>
      </View>
    </View>
  );
}

export function CompareMetricDetailBody({
  row,
  entries,
  seriesColors,
  periodEndDate,
}: {
  readonly row: CompareMatrixRow;
  readonly entries: readonly CompareCompanyBundle[];
  readonly seriesColors: readonly string[];
  readonly periodEndDate: string | null;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const captionSize = typography.scale.caption.fontSize;
  const directionText =
    row.direction === "HIGHER_IS_BETTER"
      ? "Cao hơn thuận lợi hơn"
      : row.direction === "LOWER_IS_BETTER"
        ? "Thấp hơn an toàn hơn"
        : "Chỉ tiêu tham chiếu";

  return (
    <View style={{ paddingHorizontal: spacing[4], paddingVertical: spacing[3], gap: spacing[3] }}>
      <View style={[styles.directionBadge, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, paddingHorizontal: spacing["2_5"], paddingVertical: spacing["1_5"] }]}>
        <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "600" }}>
          {`Chiều đánh giá: ${directionText}`}
        </Text>
      </View>

      {entries.map((entry, idx) => {
        const dotColor = seriesColors[idx % seriesColors.length];
        const cell = evaluateCompareCell(row, entry, periodEndDate, "VALUE");
        const summaryItem = entry.summaryQuery.data?.items.find((it) => it.metric_name === row.id);
        const profile = entry.profileQuery.data;

        const sparkPoints: (number | null)[] =
          summaryItem?.sparkline && summaryItem.sparkline.length > 0
            ? summaryItem.sparkline
            : row.kind === "quant" && profile
              ? profile.ml_scores.slice(-8).map((m) => {
                  if (row.id === "calibrated_distress_prob") return m.calibrated_distress_prob ?? null;
                  if (row.id === "altman_z_double_prime") return m.altman_z_double_prime ?? null;
                  if (row.id === "altman_em_score") return m.altman_em_score ?? null;
                  if (row.id === "beneish_m8_score") return m.beneish_m8_score ?? null;
                  if (row.id === "piotroski_f_score") return m.piotroski_f_score ?? null;
                  return null;
                })
              : profile
                ? profile.ratios_table.slice(-8).map((r) => {
                    const v = r[row.id];
                    return typeof v === "number" && Number.isFinite(v) ? v : null;
                  })
                : [];

        const pRank =
          typeof summaryItem?.percentile_rank === "number" && Number.isFinite(summaryItem.percentile_rank)
            ? `P${formatIntegerVi(summaryItem.percentile_rank)}`
            : null;
        const fmtType = summaryItem?.format_type ?? row.formatType;

        return (
          <View
            key={entry.ticker}
            testID={`s19-detail-card-${entry.ticker}`}
            style={[
              styles.detailCard,
              { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing[3], gap: spacing[2] },
            ]}
          >
            <View style={[styles.headerRow, { gap: spacing[2] }]}>
              <View style={styles.headerTickerRow}>
                <View style={[styles.seriesDot, { backgroundColor: dotColor, borderRadius: radius.pill }]} />
                <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700" }]}>
                  {entry.ticker}
                </Text>
                {pRank ? (
                  <View style={[styles.pctChip, { backgroundColor: colors.brand.accentSoft, borderRadius: radius.sm, paddingHorizontal: spacing["1_5"], paddingVertical: 2 }]}>
                    <Text style={[TABULAR_NUMS_STYLE, { color: colors.brand.accentInk, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" }]}>
                      {pRank}
                    </Text>
                  </View>
                ) : null}
              </View>
              <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700" }]}>
                {cell.text}
              </Text>
            </View>

            <SparklineSvg
              testID={`s19-detail-spark-${entry.ticker}`}
              points={sparkPoints}
              height={36}
              tone={idx === 0 ? "brand" : idx === 1 ? "up" : "neutral"}
              accessibilityLabel={`Xu hướng ${row.label} của ${entry.ticker}`}
            />

            {summaryItem ? (
              <View style={[styles.peerStrip, { gap: spacing[2] }]}>
                <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize }]}>
                  {`P25: ${formatRatioByTypeVi(summaryItem.peer_p25, fmtType)}`}
                </Text>
                <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" }]}>
                  {`TV: ${formatRatioByTypeVi(summaryItem.peer_median, fmtType)}`}
                </Text>
                <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize }]}>
                  {`P75: ${formatRatioByTypeVi(summaryItem.peer_p75, fmtType)}`}
                </Text>
                <Text style={{ color: colors.ink.subtle, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize }}>
                  {`(${formatIntegerVi(summaryItem.peer_count)} DN)`}
                </Text>
              </View>
            ) : null}
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  headerRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  tickerChip: { flexDirection: "row", alignItems: "center", minHeight: 32, borderWidth: 1, borderCurve: "continuous" },
  seriesDot: { width: 8, height: 8 },
  seriesDotSmall: { width: 6, height: 6 },
  chipLabelBtn: { minHeight: 30, justifyContent: "center" },
  chipRemoveBtn: { width: 22, height: 22, alignItems: "center", justifyContent: "center" },
  addRow: { flexDirection: "row", alignItems: "center" },
  addInput: { flex: 1, minHeight: 40, borderWidth: 1, borderCurve: "continuous" },
  peerChip: { flexDirection: "row", alignItems: "center", minHeight: 32, borderWidth: 1, borderCurve: "continuous" },
  autoFillBtn: { minHeight: 28, borderWidth: 1, justifyContent: "center", alignItems: "center" },
  noticeBox: { flexDirection: "row", alignItems: "flex-start", borderWidth: 1, borderCurve: "continuous" },
  modeToggleWrap: { flexDirection: "row", alignItems: "center", borderWidth: 1, borderCurve: "continuous" },
  modePill: { minHeight: 28, justifyContent: "center", alignItems: "center", borderCurve: "continuous" },
  catPill: { minHeight: 30, borderWidth: 1, justifyContent: "center", alignItems: "center" },
  matrixSurface: { borderWidth: 1, borderCurve: "continuous", overflow: "hidden" },
  matrixHeaderRow: { flexDirection: "row", alignItems: "center", borderBottomWidth: 1 },
  matrixRow: { flexDirection: "row", alignItems: "center" },
  labelCell: { justifyContent: "center" },
  valueCell: { alignItems: "flex-end", justifyContent: "center" },
  headerTickerRow: { flexDirection: "row", alignItems: "center", gap: 5 },
  directionBadge: { borderWidth: 1, borderCurve: "continuous", alignSelf: "flex-start" },
  detailCard: { borderWidth: 1, borderCurve: "continuous" },
  pctChip: { borderCurve: "continuous" },
  peerStrip: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
});
