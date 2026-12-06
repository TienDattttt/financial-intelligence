import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type {
  MetaDictionaryResponse,
  ModelCardResponse,
  QualitySummaryPageResponse,
  RatioDictionaryItem,
} from "@/api/queries/private-b2b-ops";
import { sanitizeTextVi } from "@/compliance/legal";
import { EmptyState, FormField, KpiMetricTile, RiskTierBadge, TT99WarningBanner } from "@/components";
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

export function DictionaryTabView({
  dictionary,
}: {
  readonly dictionary: MetaDictionaryResponse;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState<CategoryFilter>("ALL");

  const filteredRatios = useMemo(() => {
    const q = normalizeSearchText(search);
    return dictionary.ratios.filter((item) => {
      if (category !== "ALL" && item.category !== category) {
        return false;
      }
      if (!q) return true;
      const haystack = normalizeSearchText(
        `${item.display_name_vn} ${item.formula_display} ${item.description_vn}`,
      );
      return haystack.includes(q);
    });
  }, [category, dictionary.ratios, search]);

  const filteredFlags = useMemo(() => {
    const q = normalizeSearchText(search);
    if (!q) return dictionary.red_flags;
    return dictionary.red_flags.filter((item) =>
      normalizeSearchText(
        `${item.title_vn} ${item.methodology_ref} ${item.description_vn}`,
      ).includes(q),
    );
  }, [dictionary.red_flags, search]);

  return (
    <View testID="s22-dictionary-tab" style={{ gap: spacing[3] }}>
      <FormField
        testID="s22-dictionary-search"
        label="Tìm kiếm chỉ tiêu hoặc quy tắc cảnh báo"
        value={search}
        onChangeText={setSearch}
        placeholder="ROE, biên lợi nhuận, dòng tiền..."
      />

      <View style={[styles.chipRow, { gap: spacing["1_5"] }]}>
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
                styles.chip,
                {
                  backgroundColor: active
                    ? colors.brand.accentSoft
                    : colors.surface.surfaceMuted,
                  borderColor: active ? colors.brand.accentInk : colors.border.default,
                  borderRadius: radius.pill,
                  paddingHorizontal: spacing["2_5"],
                  paddingVertical: spacing[1],
                },
              ]}
            >
              <Text
                style={{
                  color: active ? colors.brand.accentInk : colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: active ? "700" : "500",
                }}
              >
                {CATEGORY_LABELS[cat]}
              </Text>
            </Pressable>
          );
        })}
      </View>

      <Text
        style={{
          color: colors.ink.primary,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.sectionTitle.fontSize,
          fontWeight: "700",
        }}
      >
        {`Tỷ số tài chính (${filteredRatios.length})`}
      </Text>

      {filteredRatios.length === 0 ? (
        <EmptyState
          title="Không tìm thấy tỷ số phù hợp"
          description="Thử xóa bộ lọc hoặc nhập từ khóa tiếng Việt khác."
        />
      ) : (
        filteredRatios.map((ratio) => (
          <View
            key={ratio.ratio_name}
            style={[
              styles.card,
              {
                backgroundColor: colors.surface.surface,
                borderColor: colors.border.default,
                borderRadius: radius.md,
                padding: spacing[3],
                gap: 4,
              },
            ]}
          >
            <View style={styles.rowBetween}>
              <Text
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.body.fontSize,
                  fontWeight: "700",
                  flex: 1,
                }}
              >
                {sanitizeTextVi(ratio.display_name_vn, ratio.ratio_name)}
              </Text>
              <Text
                style={{
                  color: colors.brand.accentInk,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "600",
                }}
              >
                {DIRECTION_LABELS[ratio.direction]}
              </Text>
            </View>
            <Text
              selectable
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {`${sanitizeTextVi(ratio.formula_display)} (${ratio.unit})`}
            </Text>
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                lineHeight: typography.scale.bodyCompact.lineHeight,
              }}
            >
              {sanitizeTextVi(ratio.description_vn)}
            </Text>
          </View>
        ))
      )}

      <Text
        style={{
          color: colors.ink.primary,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.sectionTitle.fontSize,
          fontWeight: "700",
          marginTop: spacing[2],
        }}
      >
        {`Quy tắc cảnh báo định lượng (${filteredFlags.length})`}
      </Text>

      {filteredFlags.map((flag, idx) => (
        <View
          key={`${flag.flag_code}-${idx}`}
          style={[
            styles.card,
            {
              backgroundColor: colors.surface.surface,
              borderColor: colors.border.default,
              borderRadius: radius.md,
              padding: spacing[3],
              gap: 4,
            },
          ]}
        >
          <View style={styles.rowBetween}>
            <Text
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.body.fontSize,
                fontWeight: "700",
                flex: 1,
              }}
            >
              {sanitizeTextVi(flag.title_vn, "Quy tắc cảnh báo")}
            </Text>
            <Text
              style={{
                color:
                  flag.default_severity === "CRITICAL" || flag.default_severity === "HIGH"
                    ? colors.risk.high
                    : colors.risk.mid,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "700",
              }}
            >
              {flag.default_severity}
            </Text>
          </View>
          <Text
            style={{
              color: colors.ink.subtle,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {`Tham chiếu: ${sanitizeTextVi(flag.methodology_ref)}`}
          </Text>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              lineHeight: typography.scale.bodyCompact.lineHeight,
            }}
          >
            {sanitizeTextVi(flag.description_vn)}
          </Text>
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
  const { colors, radius, spacing, typography } = useTheme();
  const oosSummary = modelCard.walk_forward.summary_all_oos[0];
  const cutoffs = modelCard.risk_tier_cutoffs;

  return (
    <View testID="s22-model-card-tab" style={{ gap: spacing[3] }}>
      <View style={[styles.kpiGrid, { gap: spacing[2] }]}>
        <KpiMetricTile
          label="Phiên bản mô hình"
          value={modelCard.model_version}
          style={styles.kpiHalf}
        />
        <KpiMetricTile
          label="Số đặc trưng"
          value={formatIntegerVi(modelCard.feature_count)}
          style={styles.kpiHalf}
        />
        <KpiMetricTile
          label="ROC-AUC (OOS TB)"
          value={formatNumberVi(oosSummary?.yearly_roc_auc_mean, 3)}
          style={styles.kpiHalf}
        />
        <KpiMetricTile
          label="PR-AUC (OOS TB)"
          value={formatNumberVi(oosSummary?.yearly_pr_auc_mean, 3)}
          style={styles.kpiHalf}
        />
      </View>

      <View
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing[4],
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
          Ngưỡng phân nhóm R1–R5 (TTC PD)
        </Text>
        <Text
          selectable
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
            },
          ]}
        >
          {`R2 >= ${formatPercentVi(cutoffs.R2_min_pd, { decimals: 2 })} · R3 >= ${formatPercentVi(cutoffs.R3_min_pd, { decimals: 2 })} · R4 >= ${formatPercentVi(cutoffs.R4_min_pd, { decimals: 2 })} · R5 >= ${formatPercentVi(cutoffs.R5_min_pd, { decimals: 2 })}`}
        </Text>
        <Text
          style={{
            color: colors.ink.subtle,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
          }}
        >
          {`Độ đơn điệu R1–R5: ${modelCard.risk_tier_reliability.is_monotone_non_decreasing ? "Đạt chuẩn đơn điệu tăng" : "Đang rà soát"} · Huấn luyện đến ${formatDateVi(modelCard.trained_as_of)}`}
        </Text>
      </View>

      {modelCard.case_studies.length > 0 ? (
        <View
          style={[
            styles.card,
            {
              backgroundColor: colors.surface.surface,
              borderColor: colors.border.default,
              borderRadius: radius.lg,
              padding: spacing[4],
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
            Nghiên cứu tình huống cảnh báo sớm
          </Text>
          {modelCard.case_studies.slice(0, 5).map((cs, idx) => (
            <View
              key={`${cs.ticker}-${idx}`}
              style={[
                styles.subCard,
                {
                  backgroundColor: colors.surface.surfaceMuted,
                  borderColor: colors.border.default,
                  borderRadius: radius.md,
                  padding: spacing["2_5"],
                },
              ]}
            >
              <View style={styles.rowBetween}>
                <Text
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.body.fontSize,
                    fontWeight: "700",
                  }}
                >
                  {`${cs.ticker}${cs.company_name_vn ? ` · ${sanitizeTextVi(cs.company_name_vn)}` : ""}`}
                </Text>
                {cs.peak_risk_tier ? <RiskTierBadge tier={cs.peak_risk_tier} /> : null}
              </View>
              <Text
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  marginTop: 2,
                }}
              >
                {`Cảnh báo sớm ${cs.early_warning_lead_quarters ?? "—"} quý (${cs.early_warning_lead_days ?? "—"} ngày) · PD đỉnh ${formatPercentVi(cs.peak_pd, { decimals: 1 })}`}
              </Text>
            </View>
          ))}
        </View>
      ) : null}

      {modelCard.limitations.length > 0 ? (
        <View
          style={[
            styles.card,
            {
              backgroundColor: colors.surface.surface,
              borderColor: colors.border.default,
              borderRadius: radius.lg,
              padding: spacing[4],
              gap: spacing[1],
            },
          ]}
        >
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "700",
            }}
          >
            Giới hạn phương pháp luận
          </Text>
          {modelCard.limitations.map((lim, idx) => (
            <Text
              key={`lim-${idx}`}
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
              }}
            >
              {`• ${sanitizeTextVi(lim)}`}
            </Text>
          ))}
        </View>
      ) : null}
    </View>
  );
}

export function Tt99MrmTabView({
  modelCard,
  qualitySummary,
}: {
  readonly modelCard?: ModelCardResponse;
  readonly qualitySummary?: QualitySummaryPageResponse;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const gate = modelCard?.tt99_mrm_gate;
  const psi = modelCard?.taxonomy_drift_psi;

  return (
    <View testID="s22-tt99-tab" style={{ gap: spacing[3] }}>
      <TT99WarningBanner
        visible
        message={
          gate?.summary_vi
            ? sanitizeTextVi(gate.summary_vi)
            : "Cổng kiểm soát rủi ro mô hình (MRM) theo dõi dịch chuyển phân phối PSI và tỷ lệ khuyết thiếu khi chuyển đổi từ Thông tư 200/2014 sang Thông tư 99/2025/TT-BTC."
        }
      />

      {gate ? (
        <View style={[styles.kpiGrid, { gap: spacing[2] }]}>
          <KpiMetricTile
            label="Trạng thái cổng MRM"
            value={gate.verdict}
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
        <View
          style={[
            styles.card,
            {
              backgroundColor: colors.surface.surface,
              borderColor: colors.border.default,
              borderRadius: radius.lg,
              padding: spacing[4],
              gap: spacing[1],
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
            Kiểm định ổn định liên chuẩn mực (PSI)
          </Text>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
            }}
          >
            {`${psi.reference_taxonomy} (${formatIntegerVi(psi.reference_rows)} dòng) → ${psi.target_taxonomy} (${formatIntegerVi(psi.target_rows)} dòng)`}
          </Text>
          <Text
            selectable
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.caption.fontSize,
              },
            ]}
          >
            {`PSI TB: ${formatNumberVi(psi.mean_feature_psi, 3)} · PSI điểm số: ${formatNumberVi(psi.score_drift?.score_psi, 3)}`}
          </Text>
        </View>
      ) : null}

      {qualitySummary ? (
        <View
          style={[
            styles.card,
            {
              backgroundColor: colors.surface.surface,
              borderColor: colors.border.default,
              borderRadius: radius.lg,
              padding: spacing[4],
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
            {`Tổng hợp kiểm định chất lượng dữ liệu (${formatIntegerVi(qualitySummary.total)} bản ghi)`}
          </Text>
          {qualitySummary.items.slice(0, 10).map((item, idx) => (
            <View
              key={`${item.period_end_date}-${item.taxonomy_version}-${idx}`}
              style={[
                styles.subCard,
                {
                  backgroundColor: colors.surface.surfaceMuted,
                  borderColor: colors.border.default,
                  borderRadius: radius.md,
                  padding: spacing["2_5"],
                },
              ]}
            >
              <View style={styles.rowBetween}>
                <Text
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.label.fontSize,
                    fontWeight: "600",
                  }}
                >
                  {`${formatDateVi(item.period_end_date)} · ${item.statement_scope} · ${item.taxonomy_version}`}
                </Text>
                <Text
                  style={{
                    color:
                      item.quality_status === "PASS"
                        ? colors.risk.low
                        : colors.risk.mid,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "700",
                  }}
                >
                  {item.quality_status}
                </Text>
              </View>
              {item.warning_codes.length > 0 ? (
                <Text
                  style={{
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    marginTop: 2,
                  }}
                >
                  {`Cảnh báo: ${item.warning_codes.join(", ")}`}
                </Text>
              ) : null}
            </View>
          ))}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  subCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  rowBetween: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  chipRow: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  chip: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  kpiGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  kpiHalf: {
    flexGrow: 1,
    minWidth: "46%",
  },
});
