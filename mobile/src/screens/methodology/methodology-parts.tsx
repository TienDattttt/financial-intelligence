import React, { useDeferredValue, useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useRouter, type Href } from "expo-router";

import type { SnapshotOverviewResponse } from "@/api/queries/overview";
import type {
  AuditQuarantineItem,
  MetaDictionaryResponse,
  ModelCardResponse,
  QualitySummaryItem,
  QualitySummaryPageResponse,
  RatioDictionaryItem,
} from "@/api/queries/private-b2b-ops";
import { sanitizeFormulaDisplayVi, sanitizeTextVi } from "@/compliance/legal";
import { formatTaxonomyLabelVi } from "@/compliance/ratio-lineage-catalog";
import {
  Button,
  ChevronDownIcon,
  ChevronRightIcon,
  EmptyState,
  FormField,
  KpiMetricTile,
  RiskTierBadge,
  TT99WarningBanner,
} from "@/components";
import {
  PsiDriftBarSvg,
  TierReliabilityBarSvg,
  WalkForwardBarChartSvg,
  WalkForwardYearlyLineSvg,
} from "@/components/charts/methodology-charts-svg";
import { RiskDistributionBar } from "@/components/finance-visuals";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatIntegerVi,
  formatNumberVi,
  formatPercentVi,
  normalizeSearchText,
} from "@/utils/format-vn";

type CategoryFilter = "ALL" | RatioDictionaryItem["category"];

const CATEGORY_LABELS: Record<CategoryFilter, string> = {
  ALL: "Tất cả",
  PROFITABILITY: "Sinh lời",
  LIQUIDITY: "Thanh khoản",
  LEVERAGE: "Đòn bẩy",
  EFFICIENCY: "Hiệu suất",
  CASH_FLOW: "Dòng tiền",
  GROWTH: "Tăng trưởng",
  FORENSIC: "Kiểm tra kế toán",
};

const DIRECTION_LABELS: Record<RatioDictionaryItem["direction"], string> = {
  HIGHER_IS_BETTER: "Cao hơn tích cực",
  LOWER_IS_BETTER: "Thấp hơn tích cực",
  NEUTRAL: "Trung tính",
};

const SEVERITY_LABELS_VI: Record<string, string> = {
  CRITICAL: "Nghiêm trọng",
  HIGH: "Mức cao",
  MEDIUM: "Trung bình",
  LOW: "Thấp",
  WARNING: "Cảnh báo",
  INFO: "Thông tin",
};

const MRM_VERDICT_LABELS_VI: Record<string, string> = {
  INSUFFICIENT_TT99_SAMPLES: "Chưa đủ mẫu TT99",
  SHADOW_MONITORING: "Giám sát song song",
  READY_FOR_GA: "Đạt chuẩn vận hành",
  DRIFT_BREACH: "Vượt ngưỡng dịch chuyển",
};

const QUALITY_STATUS_LABELS_VI: Record<string, string> = {
  PASS: "Đạt chuẩn",
  WARN: "Cảnh báo",
  WARNING: "Cảnh báo",
  FAIL: "Không đạt",
  FAILED: "Không đạt",
  QUARANTINED: "Đã cách ly",
};

const SCOPE_LABELS_VI: Record<string, string> = {
  CONSOLIDATED: "Hợp nhất",
  SEPARATE: "Riêng lẻ",
};

const FORMULA_REFERENCES: readonly {
  readonly id: string;
  readonly title: string;
  readonly formula: string;
  readonly cutoffs: string;
  readonly note: string;
}[] = [
  {
    id: "altman",
    title: "Altman Z″ (Thị trường mới nổi)",
    formula: "Z″ = 3,25 + 6,56×X1 + 3,26×X2 + 6,72×X3 + 1,05×X4",
    cutoffs: "An toàn > 5,85 · Vùng xám 4,15–5,85 · Nguy cơ < 4,15",
    note: "Dùng vốn lưu động, LNST chưa phân phối, EBIT và VCSH trên tổng tài sản/nợ cho doanh nghiệp phi tài chính.",
  },
  {
    id: "piotroski-beneish",
    title: "Piotroski F-Score & Beneish M-Score",
    formula: "F-Score = ∑9 tiêu chí (0–9) · M8 = −4,84 + 0,92×DSRI + … + 4,679×TATA",
    cutoffs: "F-Score ≥ 7: Nền tảng tốt · M-Score > −1,78: Cảnh báo điều chỉnh LN",
    note: "Đánh giá đồng thời xu hướng sức khỏe tài chính năm gần nhất và dấu hiệu bất thường dồn tích kế toán.",
  },
  {
    id: "merton",
    title: "Merton DTD (Khoảng cách vỡ nợ cấu trúc)",
    formula: "DTD = [ln(V/D) + (μ − 0,5×σ_V²)×T] / (σ_V×√T)",
    cutoffs: "DTD < 1,5σ: Đệm vốn mỏng · DTD < 1,0σ: Rủi ro cấu trúc cao",
    note: "Đo số độ lệch chuẩn từ giá trị tài sản ước tính theo thị trường xuống ngưỡng nợ đáo hạn 1 năm.",
  },
];

const formatSeverityVi = (raw?: string | null) =>
  raw ? SEVERITY_LABELS_VI[raw.trim().toUpperCase()] ?? "Cảnh báo" : "Cảnh báo";
const formatMrmVerdictVi = (raw?: string | null) =>
  raw ? MRM_VERDICT_LABELS_VI[raw.trim().toUpperCase()] ?? "Đang giám sát" : "Đang giám sát";
const formatQualityStatusVi = (raw?: string | null) =>
  raw ? QUALITY_STATUS_LABELS_VI[raw.trim().toUpperCase()] ?? "Đang kiểm tra" : "Đang kiểm tra";
const formatStatementScopeVi = (raw?: string | null) =>
  raw ? SCOPE_LABELS_VI[raw.trim().toUpperCase()] ?? "BCTC" : "BCTC";

function roundLongFloatsInText(text: string): string {
  return text.replace(/\b(\d+\.\d{4,})\b/g, (match) => {
    const parsed = Number(match);
    return Number.isFinite(parsed) ? formatNumberVi(parsed, 3) : match;
  });
}

function formatMrmBannerMessageVi(gate: NonNullable<ModelCardResponse["tt99_mrm_gate"]> | undefined): string {
  if (!gate) {
    return "Cổng kiểm soát rủi ro mô hình (MRM) theo dõi dịch chuyển phân phối PSI và tỷ lệ khuyết thiếu khi chuyển đổi từ Thông tư 200/2014 sang Thông tư 99/2025/TT-BTC.";
  }
  if (gate.verdict.trim().toUpperCase() === "DRIFT_BREACH") {
    const psiText = gate.max_feature_psi != null ? formatNumberVi(gate.max_feature_psi, 3) : "N/A";
    const missingText = gate.max_missing_jump != null ? formatPercentVi(gate.max_missing_jump, { decimals: 1 }) : "N/A";
    return `Phát hiện dịch chuyển phân phối TT200 → TT99 vượt ngưỡng MRM (PSI tối đa ${psiText}, mức tăng khuyết thiếu ${missingText}): giữ chế độ giám sát song song.`;
  }
  return gate.summary_vi
    ? roundLongFloatsInText(sanitizeTextVi(gate.summary_vi))
    : "Cổng kiểm soát rủi ro mô hình (MRM) đang giám sát quá trình chuyển đổi chuẩn mực TT200/2014 sang TT99/2025.";
}

function formatQualityIssuerLabel(rawIssuerId: string): string {
  const raw = rawIssuerId.trim();
  if (!raw) return "Hồ sơ doanh nghiệp";
  const colonParts = raw.split(":").filter(Boolean);
  const tail = colonParts.length > 1 ? colonParts[colonParts.length - 1] ?? raw : raw;
  const cleaned = tail.replace(/_ID$/i, "").replace(/^(?:VN_|ISS_|HOSE_|HNX_|UPCOM_)/i, "");
  return cleaned.length >= 2 && cleaned.length <= 12 && /^[A-Za-z0-9-]+$/.test(cleaned)
    ? cleaned.toUpperCase()
    : `DN #${cleaned.slice(0, 8).toUpperCase()}`;
}

function formatQualityPeriodLabel(item: QualitySummaryItem): string {
  if (item.period_type.toUpperCase() === "QUARTER" && item.fiscal_quarter) {
    return `Q${item.fiscal_quarter}/${item.fiscal_year}`;
  }
  return item.fiscal_year ? `Năm ${item.fiscal_year}` : formatDateVi(item.period_end_date);
}

function useMethodStyles() {
  const { colors, radius, spacing, typography } = useTheme();
  return useMemo(
    () => ({
      colors,
      radius,
      spacing,
      typography,
      sectionTitle: {
        color: colors.ink.primary,
        fontFamily: typography.fontFamily.sansPrimary,
        fontSize: typography.scale.sectionTitle.fontSize,
        fontWeight: "700" as const,
      },
      bodyBold: {
        color: colors.ink.primary,
        fontFamily: typography.fontFamily.sansPrimary,
        fontSize: typography.scale.body.fontSize,
        fontWeight: "700" as const,
      },
      labelBold: {
        color: colors.ink.primary,
        fontFamily: typography.fontFamily.sansPrimary,
        fontSize: typography.scale.label.fontSize,
        fontWeight: "700" as const,
      },
      bodyMuted: {
        color: colors.ink.muted,
        fontFamily: typography.fontFamily.sansPrimary,
        fontSize: typography.scale.bodyCompact.fontSize,
        lineHeight: typography.scale.bodyCompact.lineHeight,
      },
      captionMuted: {
        color: colors.ink.muted,
        fontFamily: typography.fontFamily.sansPrimary,
        fontSize: typography.scale.caption.fontSize,
      },
      captionSubtle: {
        color: colors.ink.subtle,
        fontFamily: typography.fontFamily.sansPrimary,
        fontSize: typography.scale.caption.fontSize,
      },
      monoCaption: {
        color: colors.ink.muted,
        fontFamily: typography.fontFamily.monoPrimary,
        fontSize: typography.scale.caption.fontSize,
      },
      cardLg: [
        styles.card,
        { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing[4] },
      ],
      cardMd: [
        styles.card,
        { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing[3] },
      ],
      subCard: [
        styles.card,
        { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing["2_5"] },
      ],
    }),
    [colors, radius, spacing, typography],
  );
}

export function DictionaryTabView({
  dictionary,
}: {
  readonly dictionary: MetaDictionaryResponse;
}): React.ReactElement {
  const ui = useMethodStyles();
  const [search, setSearch] = useState("");
  const deferredSearch = useDeferredValue(search);
  const [category, setCategory] = useState<CategoryFilter>("ALL");
  const [openFormulaId, setOpenFormulaId] = useState<string | null>(null);

  const filteredRatios = useMemo(() => {
    const q = normalizeSearchText(deferredSearch);
    return dictionary.ratios.filter((item) => {
      if (category !== "ALL" && item.category !== category) return false;
      if (!q) return true;
      return normalizeSearchText(`${item.display_name_vn} ${item.formula_display} ${item.description_vn}`).includes(q);
    });
  }, [category, deferredSearch, dictionary.ratios]);

  const filteredFlags = useMemo(() => {
    const q = normalizeSearchText(deferredSearch);
    if (!q) return dictionary.red_flags;
    return dictionary.red_flags.filter((item) =>
      normalizeSearchText(`${item.title_vn} ${item.methodology_ref} ${item.description_vn}`).includes(q),
    );
  }, [deferredSearch, dictionary.red_flags]);

  return (
    <View testID="s22-dictionary-tab" style={{ gap: ui.spacing[3] }}>
      <FormField
        testID="s22-dictionary-search"
        label="Tìm kiếm chỉ tiêu hoặc quy tắc cảnh báo"
        value={search}
        onChangeText={setSearch}
        placeholder="ROE, biên lợi nhuận, dòng tiền..."
      />

      <View testID="s22-formula-refs" style={{ gap: ui.spacing["1_5"] }}>
        <Text style={ui.sectionTitle}>Công thức tham chiếu mô hình cổ điển</Text>
        {FORMULA_REFERENCES.map((ref) => {
          const expanded = openFormulaId === ref.id;
          return (
            <View
              key={ref.id}
              style={[
                styles.card,
                { backgroundColor: ui.colors.surface.surface, borderColor: ui.colors.border.default, borderRadius: ui.radius.md, overflow: "hidden" },
              ]}
            >
              <Pressable
                testID={`s22-formula-${ref.id}`}
                accessibilityRole="button"
                accessibilityLabel={`${expanded ? "Thu gọn" : "Mở xem"} công thức ${ref.title}`}
                accessibilityState={{ expanded }}
                onPress={() => setOpenFormulaId(expanded ? null : ref.id)}
                style={({ pressed }) => [
                  styles.rowBetween,
                  { padding: ui.spacing[3], backgroundColor: pressed ? ui.colors.surface.surfaceHover : "transparent" },
                ]}
              >
                <Text style={[ui.labelBold, styles.flexOne]}>{ref.title}</Text>
                <ChevronDownIcon size={16} color={ui.colors.ink.subtle} />
              </Pressable>
              {expanded ? (
                <View
                  style={{
                    paddingHorizontal: ui.spacing[3],
                    paddingBottom: ui.spacing[3],
                    paddingTop: ui.spacing[2],
                    gap: 4,
                    borderTopWidth: StyleSheet.hairlineWidth,
                    borderTopColor: ui.colors.border.default,
                  }}
                >
                  <Text selectable style={[ui.monoCaption, { color: ui.colors.brand.accentInk, fontWeight: "600" }]}>
                    {ref.formula}
                  </Text>
                  <Text style={[ui.captionMuted, { color: ui.colors.ink.primary, fontWeight: "600" }]}>
                    {ref.cutoffs}
                  </Text>
                  <Text style={ui.bodyMuted}>{ref.note}</Text>
                </View>
              ) : null}
            </View>
          );
        })}
      </View>

      <View style={[styles.chipRow, { gap: ui.spacing["1_5"] }]}>
        {(Object.keys(CATEGORY_LABELS) as CategoryFilter[]).map((cat) => {
          const active = category === cat;
          return (
            <Pressable
              key={cat}
              testID={`s22-cat-${cat}`}
              accessibilityRole="button"
              accessibilityLabel={`Lọc nhóm ${CATEGORY_LABELS[cat]}`}
              accessibilityState={{ selected: active }}
              onPress={() => setCategory(cat)}
              style={[
                styles.card,
                {
                  backgroundColor: active ? ui.colors.brand.accentSoft : ui.colors.surface.surfaceMuted,
                  borderColor: active ? ui.colors.brand.accentInk : ui.colors.border.default,
                  borderRadius: ui.radius.pill,
                  paddingHorizontal: ui.spacing["2_5"],
                  paddingVertical: ui.spacing[1],
                },
              ]}
            >
              <Text style={[ui.captionMuted, { color: active ? ui.colors.brand.accentInk : ui.colors.ink.primary, fontWeight: active ? "700" : "500" }]}>
                {CATEGORY_LABELS[cat]}
              </Text>
            </Pressable>
          );
        })}
      </View>

      <Text style={ui.sectionTitle}>{`Tỷ số tài chính (${filteredRatios.length})`}</Text>

      {filteredRatios.length === 0 ? (
        <EmptyState title="Không tìm thấy tỷ số phù hợp" description="Thử xóa bộ lọc hoặc nhập từ khóa tiếng Việt khác." />
      ) : (
        filteredRatios.map((ratio) => (
          <View key={ratio.ratio_name} style={[ui.cardMd, { gap: 4 }]}>
            <View style={styles.rowBetween}>
              <Text style={[ui.bodyBold, styles.flexOne]}>{sanitizeTextVi(ratio.display_name_vn, ratio.ratio_name)}</Text>
              <Text style={[ui.captionMuted, { color: ui.colors.brand.accentInk, fontWeight: "600" }]}>
                {DIRECTION_LABELS[ratio.direction]}
              </Text>
            </View>
            <Text selectable style={ui.monoCaption}>{`${sanitizeFormulaDisplayVi(ratio.formula_display)} (${ratio.unit})`}</Text>
            <Text style={ui.bodyMuted}>{sanitizeTextVi(ratio.description_vn)}</Text>
          </View>
        ))
      )}

      <Text style={[ui.sectionTitle, { marginTop: ui.spacing[2] }]}>{`Quy tắc cảnh báo định lượng (${filteredFlags.length})`}</Text>
      {filteredFlags.map((flag, idx) => (
        <View key={`${flag.flag_code}-${idx}`} style={[ui.cardMd, { gap: 4 }]}>
          <View style={styles.rowBetween}>
            <Text style={[ui.bodyBold, styles.flexOne]}>{sanitizeTextVi(flag.title_vn, "Quy tắc cảnh báo")}</Text>
            <Text
              style={[
                ui.captionMuted,
                {
                  color: flag.default_severity === "CRITICAL" || flag.default_severity === "HIGH" ? ui.colors.risk.high : ui.colors.risk.mid,
                  fontWeight: "700",
                },
              ]}
            >
              {formatSeverityVi(flag.default_severity)}
            </Text>
          </View>
          <Text style={ui.captionSubtle}>{`Tham chiếu: ${sanitizeTextVi(flag.methodology_ref)}`}</Text>
          <Text style={ui.bodyMuted}>{sanitizeTextVi(flag.description_vn)}</Text>
        </View>
      ))}
    </View>
  );
}

export function ModelCardTabView({
  modelCard,
}: {
  readonly modelCard: ModelCardResponse;
}): React.ReactElement {
  const router = useRouter();
  const ui = useMethodStyles();
  const [wfCohort, setWfCohort] = useState<"all" | "unseen">("all");
  const [wfMetric, setWfMetric] = useState<
    "roc_auc" | "pr_auc" | "brier_skill_score" | "recall_at_top_10_percent"
  >("roc_auc");
  const [expandedCaseTicker, setExpandedCaseTicker] = useState<string | null>(null);

  const oosSummary = useMemo(() => {
    const list = modelCard.walk_forward.summary_all_oos;
    return list.find((item) => item.model === "XGBoost") ?? list.find((item) => /xgboost/i.test(item.model)) ?? list[0];
  }, [modelCard.walk_forward.summary_all_oos]);
  const cutoffs = modelCard.risk_tier_cutoffs;

  return (
    <View testID="s22-model-card-tab" style={{ gap: ui.spacing[3] }}>
      <View style={[styles.kpiGrid, { gap: ui.spacing[2] }]}>
        <KpiMetricTile label="Phiên bản mô hình" value={modelCard.model_version} style={styles.kpiHalf} />
        <KpiMetricTile label="Số đặc trưng" value={formatIntegerVi(modelCard.feature_count)} style={styles.kpiHalf} />
        <KpiMetricTile
          testID="s22-kpi-roc-auc"
          label="ROC-AUC (OOS TB)"
          value={formatNumberVi(oosSummary?.yearly_roc_auc_mean, 3)}
          style={styles.kpiHalf}
        />
        <KpiMetricTile
          testID="s22-kpi-pr-auc"
          label="PR-AUC (OOS TB)"
          value={formatNumberVi(oosSummary?.yearly_pr_auc_mean, 3)}
          style={styles.kpiHalf}
        />
      </View>

      <View style={[ui.cardLg, { gap: ui.spacing[3] }]}>
        <Text style={ui.sectionTitle}>Kiểm định Walk-Forward (OOS &amp; KTC 95%)</Text>
        <WalkForwardBarChartSvg
          walkForward={modelCard.walk_forward}
          cohort={wfCohort}
          onCohortChange={setWfCohort}
          metric={wfMetric}
          onMetricChange={setWfMetric}
        />
        <View style={{ borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: ui.colors.border.default, paddingTop: ui.spacing[3], gap: ui.spacing[2] }}>
          <Text style={ui.labelBold}>Xu hướng hiệu năng theo từng năm (2021–2025)</Text>
          <WalkForwardYearlyLineSvg perYear={modelCard.walk_forward.per_year} metric={wfMetric} cohort={wfCohort} />
        </View>
      </View>

      <View style={[ui.cardLg, { gap: ui.spacing[2] }]}>
        <Text style={ui.sectionTitle}>Ngưỡng phân nhóm R1–R5 &amp; Hiệu chuẩn xác suất</Text>
        <Text selectable style={[TABULAR_NUMS_STYLE, ui.monoCaption, { fontSize: ui.typography.scale.bodyCompact.fontSize }]}>
          {`R2 >= ${formatPercentVi(cutoffs.R2_min_pd, { decimals: 2 })} · R3 >= ${formatPercentVi(cutoffs.R3_min_pd, { decimals: 2 })} · R4 >= ${formatPercentVi(cutoffs.R4_min_pd, { decimals: 2 })} · R5 >= ${formatPercentVi(cutoffs.R5_min_pd, { decimals: 2 })}`}
        </Text>
        <TierReliabilityBarSvg reliability={modelCard.risk_tier_reliability} />
        <Text style={ui.captionSubtle}>
          {`Độ đơn điệu R1–R5: ${modelCard.risk_tier_reliability.is_monotone_non_decreasing ? "Đạt chuẩn đơn điệu tăng" : "Đang rà soát"} · Huấn luyện đến ${formatDateVi(modelCard.trained_as_of)}`}
        </Text>
      </View>

      {modelCard.case_studies.length > 0 ? (
        <View style={[ui.cardLg, { gap: ui.spacing[2] }]}>
          <Text style={ui.sectionTitle}>{`Nghiên cứu tình huống cảnh báo sớm (${modelCard.case_studies.length})`}</Text>
          {modelCard.case_studies.map((cs, idx) => {
            const shapList = cs.top_3_shap_drivers ?? [];
            const shapOpen = expandedCaseTicker === `${cs.ticker}-${idx}`;
            return (
              <View
                key={`${cs.ticker}-${idx}`}
                style={[
                  styles.card,
                  { backgroundColor: ui.colors.surface.surfaceMuted, borderColor: ui.colors.border.default, borderRadius: ui.radius.md, overflow: "hidden" },
                ]}
              >
                <Pressable
                  testID={`s22-case-${cs.ticker}`}
                  accessibilityRole="button"
                  accessibilityLabel={`Mở hồ sơ doanh nghiệp ${cs.ticker}`}
                  onPress={() => router.push(`/companies/${encodeURIComponent(cs.ticker)}` as Href)}
                  style={({ pressed }) => ({
                    padding: ui.spacing["2_5"],
                    gap: 4,
                    backgroundColor: pressed ? ui.colors.surface.surfaceHover : "transparent",
                  })}
                >
                  <View style={styles.rowBetween}>
                    <Text style={[ui.bodyBold, styles.flexOne]}>
                      {`${cs.ticker}${cs.company_name_vn ? ` · ${sanitizeTextVi(cs.company_name_vn)}` : ""}`}
                    </Text>
                    <View style={styles.rowInline}>
                      {cs.peak_risk_tier ? <RiskTierBadge tier={cs.peak_risk_tier} compact /> : null}
                      <ChevronRightIcon size={16} color={ui.colors.ink.subtle} />
                    </View>
                  </View>
                  <Text style={ui.captionMuted}>
                    {`Cảnh báo sớm ${cs.early_warning_lead_quarters ?? "—"} quý (${cs.early_warning_lead_days ?? "—"} ngày) · PD đỉnh ${formatPercentVi(cs.peak_pd, { decimals: 1 })}`}
                  </Text>
                </Pressable>

                {shapList.length > 0 ? (
                  <View
                    style={{
                      borderTopWidth: StyleSheet.hairlineWidth,
                      borderTopColor: ui.colors.border.default,
                      paddingHorizontal: ui.spacing["2_5"],
                      paddingVertical: ui.spacing["1_5"],
                      gap: ui.spacing[1],
                    }}
                  >
                    <Pressable
                      testID={`s22-case-shap-${cs.ticker}`}
                      accessibilityRole="button"
                      accessibilityLabel={`${shapOpen ? "Ẩn" : "Xem"} 3 yếu tố SHAP hàng đầu của ${cs.ticker}`}
                      accessibilityState={{ expanded: shapOpen }}
                      onPress={() => setExpandedCaseTicker(shapOpen ? null : `${cs.ticker}-${idx}`)}
                      style={styles.rowBetween}
                    >
                      <Text style={[ui.captionMuted, { color: ui.colors.brand.accentInk, fontWeight: "600" }]}>
                        {shapOpen ? "Ẩn 3 yếu tố dẫn dắt (SHAP)" : "Xem 3 yếu tố dẫn dắt hàng đầu (SHAP)"}
                      </Text>
                      <ChevronDownIcon size={14} color={ui.colors.brand.accentInk} />
                    </Pressable>
                    {shapOpen
                      ? shapList.slice(0, 3).map((drv, dIdx) => (
                          <View key={`${drv.feature}-${dIdx}`} style={styles.rowBetween}>
                            <Text style={[ui.captionMuted, styles.flexOne]}>{sanitizeTextVi(drv.display_name_vn, drv.feature)}</Text>
                            <Text
                              style={[
                                TABULAR_NUMS_STYLE,
                                ui.monoCaption,
                                { color: drv.shap_delta >= 0 ? ui.colors.risk.high : ui.colors.risk.low, fontWeight: "700" },
                              ]}
                            >
                              {`${drv.shap_delta >= 0 ? "+" : ""}${formatNumberVi(drv.shap_delta, 3)}`}
                            </Text>
                          </View>
                        ))
                      : null}
                  </View>
                ) : null}
              </View>
            );
          })}
        </View>
      ) : null}

      {modelCard.limitations.length > 0 ? (
        <View style={[ui.cardLg, { gap: ui.spacing[1] }]}>
          <Text style={ui.labelBold}>Giới hạn phương pháp luận</Text>
          {modelCard.limitations.map((lim, idx) => (
            <Text key={`lim-${idx}`} style={ui.bodyMuted}>{`• ${sanitizeTextVi(lim)}`}</Text>
          ))}
        </View>
      ) : null}
    </View>
  );
}

export function Tt99MrmTabView({
  modelCard,
  qualitySummary,
  snapshotOverview,
  quarantineItems = [],
  quarantineTotal = 0,
  hasMoreQuarantine = false,
  loadingMoreQuarantine = false,
  onLoadMoreQuarantine,
}: {
  readonly modelCard?: ModelCardResponse;
  readonly qualitySummary?: QualitySummaryPageResponse;
  readonly snapshotOverview?: SnapshotOverviewResponse;
  readonly quarantineItems?: readonly AuditQuarantineItem[];
  readonly quarantineTotal?: number;
  readonly hasMoreQuarantine?: boolean;
  readonly loadingMoreQuarantine?: boolean;
  readonly onLoadMoreQuarantine?: () => void;
}): React.ReactElement {
  const ui = useMethodStyles();
  const gate = modelCard?.tt99_mrm_gate;
  const psi = modelCard?.taxonomy_drift_psi;

  return (
    <View testID="s22-tt99-tab" style={{ gap: ui.spacing[3] }}>
      <TT99WarningBanner visible message={formatMrmBannerMessageVi(gate ?? undefined)} />

      {snapshotOverview ? (
        <View testID="s22-snapshot-quality-bar-card" style={[ui.cardLg, { gap: ui.spacing[2] }]}>
          <Text style={ui.sectionTitle}>Chất lượng kỳ báo cáo công bố hiện hành</Text>
          <RiskDistributionBar
            testID="s22-snapshot-quality-bar"
            segments={[
              { key: "pass", label: "Đạt chuẩn", count: snapshotOverview.pass_periods, tone: "low" },
              { key: "warn", label: "Cảnh báo", count: snapshotOverview.warning_periods, tone: "mid" },
              { key: "quar", label: "Cách ly", count: snapshotOverview.quarantined_rows, tone: "high" },
            ]}
          />
        </View>
      ) : null}

      {gate ? (
        <View style={[styles.kpiGrid, { gap: ui.spacing[2] }]}>
          <KpiMetricTile
            label="Trạng thái cổng MRM"
            value={formatMrmVerdictVi(gate.verdict)}
            deltaText={gate.shadow_mode_active ? "Chế độ theo dõi song song" : undefined}
            style={styles.kpiHalf}
          />
          <KpiMetricTile
            label="Số mẫu TT99/2025"
            value={`${formatIntegerVi(gate.tt99_sample_count)} / ${formatIntegerVi(gate.min_ga_samples)}`}
            style={styles.kpiHalf}
          />
          <KpiMetricTile
            label="PSI tối đa"
            value={formatNumberVi(gate.max_feature_psi, 3)}
            deltaText={`Ngưỡng <= ${formatNumberVi(gate.psi_breach_threshold, 2)}`}
            style={styles.kpiHalf}
          />
          <KpiMetricTile
            label="Độ lệch khuyết thiếu"
            value={formatPercentVi(gate.max_missing_jump, { decimals: 1 })}
            style={styles.kpiHalf}
          />
        </View>
      ) : null}

      {psi ? (
        <View style={[ui.cardLg, { gap: ui.spacing[2] }]}>
          <Text style={ui.sectionTitle}>Kiểm định ổn định liên chuẩn mực (PSI)</Text>
          <Text style={ui.bodyMuted}>
            {`${formatTaxonomyLabelVi(psi.reference_taxonomy)} (${formatIntegerVi(psi.reference_rows)} dòng) → ${formatTaxonomyLabelVi(psi.target_taxonomy)} (${formatIntegerVi(psi.target_rows)} dòng)`}
          </Text>
          <Text selectable style={[TABULAR_NUMS_STYLE, ui.monoCaption]}>
            {`PSI TB: ${formatNumberVi(psi.mean_feature_psi, 3)} · PSI điểm số: ${formatNumberVi(psi.score_drift?.score_psi, 3)}`}
          </Text>
          <PsiDriftBarSvg drift={psi} />
        </View>
      ) : null}

      {qualitySummary ? (
        <View style={[ui.cardLg, { gap: ui.spacing[2] }]}>
          <Text style={ui.sectionTitle}>
            {`Tổng hợp kiểm định chất lượng dữ liệu (${formatIntegerVi(qualitySummary.total)} bản ghi)`}
          </Text>
          {qualitySummary.items.slice(0, 10).map((item, idx) => {
            const statusUpper = item.quality_status.trim().toUpperCase();
            const statusColor =
              statusUpper === "PASS"
                ? ui.colors.risk.low
                : statusUpper === "FAIL" || statusUpper === "FAILED" || statusUpper === "QUARANTINED"
                  ? ui.colors.risk.high
                  : ui.colors.risk.mid;
            const filingsSuffix = item.filing_ids.length > 0 ? ` · ${formatIntegerVi(item.filing_ids.length)} hồ sơ` : "";
            return (
              <View
                key={`${item.issuer_id}-${item.period_end_date}-${item.statement_scope}-${item.taxonomy_version}-${idx}`}
                style={[ui.subCard, { gap: 3 }]}
              >
                <View style={styles.rowBetween}>
                  <Text style={[ui.labelBold, styles.flexOne]}>
                    {`${formatQualityIssuerLabel(item.issuer_id)} · ${formatQualityPeriodLabel(item)} (${formatDateVi(item.period_end_date)})`}
                  </Text>
                  <Text style={[ui.captionMuted, { color: statusColor, fontWeight: "700" }]}>
                    {formatQualityStatusVi(item.quality_status)}
                  </Text>
                </View>
                <Text style={ui.captionMuted}>
                  {`${formatStatementScopeVi(item.statement_scope)} · ${formatTaxonomyLabelVi(item.taxonomy_version)}${filingsSuffix}`}
                </Text>
                {item.warning_codes.length > 0 ? (
                  <Text style={[ui.captionMuted, { color: ui.colors.risk.mid, marginTop: 2 }]}>
                    {`Ghi nhận ${formatIntegerVi(item.warning_codes.length)} lưu ý kiểm tra dữ liệu`}
                  </Text>
                ) : null}
              </View>
            );
          })}
        </View>
      ) : null}

      <View testID="s22-public-quarantine-section" style={[ui.cardLg, { gap: ui.spacing[2] }]}>
        <Text style={ui.sectionTitle}>
          {`Danh sách hồ sơ bị cách ly công khai (${formatIntegerVi(quarantineTotal)})`}
        </Text>
        {quarantineItems.length === 0 ? (
          <Text style={ui.bodyMuted}>Không có hồ sơ báo cáo nào đang bị cách ly trong bản công bố hiện tại.</Text>
        ) : (
          <>
            {quarantineItems.map((qItem, idx) => (
              <View key={`${qItem.filing_id}-${qItem.rule_code}-${idx}`} testID={`s22-quarantine-row-${idx}`} style={[ui.subCard, { gap: 3 }]}>
                <View style={styles.rowBetween}>
                  <Text style={[ui.labelBold, styles.flexOne]}>
                    {`${formatQualityIssuerLabel(qItem.issuer_id)} · ${formatDateVi(qItem.period_end_date)}`}
                  </Text>
                  <Text style={[ui.captionMuted, { color: ui.colors.risk.high, fontWeight: "700" }]}>
                    {formatSeverityVi(qItem.severity)}
                  </Text>
                </View>
                <Text style={ui.captionMuted}>
                  {`${formatStatementScopeVi(qItem.statement_scope)} · ${formatTaxonomyLabelVi(qItem.taxonomy_version)} · Cách ly ${formatDateVi(qItem.quarantined_at)}`}
                </Text>
              </View>
            ))}
            {hasMoreQuarantine && onLoadMoreQuarantine ? (
              <Button
                testID="s22-quarantine-load-more"
                title="Tải thêm"
                variant="secondary"
                size="sm"
                loading={loadingMoreQuarantine}
                onPress={onLoadMoreQuarantine}
              />
            ) : null}
          </>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  rowBetween: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  rowInline: { flexDirection: "row", alignItems: "center", gap: 6 },
  chipRow: { flexDirection: "row", flexWrap: "wrap" },
  kpiGrid: { flexDirection: "row", flexWrap: "wrap" },
  kpiHalf: { flexGrow: 1, minWidth: "46%" },
});
