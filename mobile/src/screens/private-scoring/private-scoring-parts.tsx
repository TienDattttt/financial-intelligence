import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type {
  PrivateDossierPreviewResponse,
  PrivateDossierSummaryItem,
  PrivateScoreResponse,
} from "@/api/queries/private-b2b-ops";
import { sanitizeTextVi } from "@/compliance/legal";
import { Button, KpiMetricTile, RiskTierBadge, TT99WarningBanner } from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";

const QG1_STATUS_LABELS_VI: Record<"PASS" | "WARNING" | "FAIL", string> = {
  PASS: "Đạt kiểm tra QG1",
  WARNING: "Cảnh báo QG1",
  FAIL: "Không đạt QG1",
};

function resolveQg1BadgePalette(
  status: "PASS" | "WARNING" | "FAIL",
  colors: ReturnType<typeof useTheme>["colors"],
) {
  if (status === "PASS") {
    return { bg: colors.risk.lowSoft, fg: colors.risk.low };
  }
  if (status === "WARNING") {
    return { bg: colors.risk.midSoft, fg: colors.risk.mid };
  }
  return { bg: colors.risk.highSoft, fg: colors.risk.high };
}

export function Qg1VerificationCard({
  preview,
  scoring,
  onScore,
}: {
  readonly preview: PrivateDossierPreviewResponse;
  readonly scoring: boolean;
  readonly onScore: () => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const palette = resolveQg1BadgePalette(preview.qg1.status, colors);
  const discrepancies = preview.qg1.discrepancies ?? [];
  const warnings = preview.qg1.warnings ?? [];
  const isTt99 = preview.taxonomy_version === "VAS_TT99_2025";

  return (
    <View
      testID="s21-qg1-card"
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[4],
          gap: spacing[3],
        },
      ]}
    >
      <View style={styles.rowBetween}>
        <View style={styles.flexOne}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              fontWeight: "700",
            }}
          >
            {sanitizeTextVi(preview.company_name, "Hồ sơ doanh nghiệp")}
          </Text>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              marginTop: 2,
            }}
          >
            {`${preview.taxonomy_version} · ${preview.periods.length} kỳ · Lưu tối đa ${preview.retention_days} ngày`}
          </Text>
        </View>

        <View
          testID="s21-qg1-status-badge"
          style={[
            styles.pill,
            {
              backgroundColor: palette.bg,
              borderRadius: radius.pill,
              paddingHorizontal: spacing["2_5"],
              paddingVertical: 4,
            },
          ]}
        >
          <Text
            style={{
              color: palette.fg,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "700",
            }}
          >
            {QG1_STATUS_LABELS_VI[preview.qg1.status]}
          </Text>
        </View>
      </View>

      {isTt99 ? (
        <TT99WarningBanner
          visible
          message="Hồ sơ đang sử dụng biểu mẫu Thông tư 99/2025/TT-BTC; đối chiếu chuyển đổi chỉ tiêu với DN niêm yết TT200 theo dữ liệu chuyển đổi chuẩn mực."
        />
      ) : null}

      {discrepancies.length > 0 ? (
        <View testID="s21-qg1-discrepancies" style={{ gap: spacing[2] }}>
          {discrepancies.map((item, idx) => (
            <View
              key={`${item.period_end_date}-${item.rule_code}-${idx}`}
              style={[
                styles.subCard,
                {
                  backgroundColor: colors.risk.highSoft,
                  borderColor: colors.risk.high,
                  borderRadius: radius.md,
                  padding: spacing[3],
                  gap: 4,
                },
              ]}
            >
              <Text
                selectable
                style={{
                  color: colors.risk.high,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.label.fontSize,
                  fontWeight: "700",
                }}
              >
                {`${formatDateVi(item.period_end_date)} · ${item.severity}`}
              </Text>
              <Text
                selectable
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.bodyCompact.fontSize,
                  lineHeight: typography.scale.bodyCompact.lineHeight,
                }}
              >
                {sanitizeTextVi(item.message_vi, "Phát hiện chênh lệch cân đối kế toán QG1.")}
              </Text>
              {item.abs_residual_vnd !== null && item.abs_residual_vnd !== undefined ? (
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
                  {`Chênh lệch tuyệt đối: ${formatNumberVi(item.abs_residual_vnd, 0)} đ`}
                </Text>
              ) : null}
            </View>
          ))}
        </View>
      ) : null}

      {warnings.length > 0 ? (
        <View style={{ gap: spacing[1] }}>
          {warnings.map((w, idx) => (
            <Text
              key={`qg1-warn-${idx}`}
              selectable
              style={{
                color: colors.risk.mid,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {`• ${sanitizeTextVi(w, "Cảnh báo kiểm tra dữ liệu đầu vào.")}`}
            </Text>
          ))}
        </View>
      ) : null}

      <Button
        testID="s21-score-btn"
        title={preview.qg1.can_score ? "Chấm điểm rủi ro & Stress-test" : "Không thể chấm điểm (QG1 FAIL)"}
        variant="primary"
        disabled={!preview.qg1.can_score}
        loading={scoring}
        onPress={onScore}
      />
    </View>
  );
}

export function PrivateScoreResultCard({
  score,
}: {
  readonly score: PrivateScoreResponse;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const ml = score.ml_assessment;

  return (
    <View
      testID="s21-score-result-card"
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[4],
          gap: spacing[3],
        },
      ]}
    >
      <View style={styles.rowBetween}>
        <View style={styles.flexOne}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              fontWeight: "700",
            }}
          >
            Kết quả phân tích rủi ro cô lập
          </Text>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {`Chế độ: ${ml.ml_mode} · Kỳ ${formatDateVi(score.scored_period_end_date)}`}
          </Text>
        </View>
        {ml.risk_tier ? <RiskTierBadge tier={ml.risk_tier} /> : null}
      </View>

      <View style={[styles.kpiGrid, { gap: spacing[2] }]}>
        <KpiMetricTile
          label="Xác suất PD (hiệu chỉnh)"
          value={
            ml.calibrated_distress_prob !== null && ml.calibrated_distress_prob !== undefined
              ? formatPercentVi(ml.calibrated_distress_prob, { decimals: 2 })
              : "Chưa hiệu chỉnh"
          }
          style={styles.kpiHalf}
        />
        <KpiMetricTile
          label="Độ phủ chỉ tiêu kế toán"
          value={formatPercentVi(ml.accounting_feature_coverage, { decimals: 1 })}
          style={styles.kpiHalf}
        />
        <KpiMetricTile
          label="Altman Z'' (EM)"
          value={formatNumberVi(score.classical.altman_z_double_prime, 2)}
          deltaText={score.classical.altman_zone ?? undefined}
          style={styles.kpiHalf}
        />
        <KpiMetricTile
          label="Piotroski F-Score"
          value={
            score.classical.piotroski_f_score !== null &&
            score.classical.piotroski_f_score !== undefined
              ? `${score.classical.piotroski_f_score}/9`
              : "—"
          }
          style={styles.kpiHalf}
        />
      </View>

      <View
        style={[
          styles.subCard,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderColor: colors.border.default,
            borderRadius: radius.md,
            padding: spacing[3],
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
          {`Stress-test (${sanitizeTextVi(score.stress_test.scenario_name, "IMF WP/15/216")})`}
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
          {`ICR: ${formatMultipleVi(score.stress_test.baseline_interest_coverage)} → ${formatMultipleVi(score.stress_test.stressed_interest_coverage)}`}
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
          {`EBIT: ${formatVndBillionsVi(score.stress_test.baseline_ebit_vnd, { withUnit: true })} → ${formatVndBillionsVi(score.stress_test.stressed_ebit_vnd, { withUnit: true })}`}
        </Text>
      </View>

      {ml.coverage_warning_vi ? (
        <Text
          selectable
          style={{
            color: colors.risk.mid,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
          }}
        >
          {sanitizeTextVi(ml.coverage_warning_vi)}
        </Text>
      ) : null}

      {score.red_flags.length > 0 ? (
        <View style={{ gap: spacing["1_5"] }}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "700",
            }}
          >
            {`Dấu hiệu cảnh báo phát hiện (${score.red_flags.length})`}
          </Text>
          {score.red_flags.map((rf, idx) => (
            <View
              key={`${rf.flag_code}-${idx}`}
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
              <Text
                style={{
                  color: colors.risk.high,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.label.fontSize,
                  fontWeight: "600",
                }}
              >
                {`${sanitizeTextVi(rf.flag_title_vn, "Cảnh báo định lượng")} (${rf.severity})`}
              </Text>
              <Text
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  marginTop: 2,
                }}
              >
                {sanitizeTextVi(rf.explanation_text_vn)}
              </Text>
            </View>
          ))}
        </View>
      ) : null}

      <Text
        style={{
          color: colors.ink.subtle,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.caption.fontSize,
        }}
      >
        {`Xử lý cô lập: ${score.ducklake_contaminated === false && score.ml_labels_modified === false ? "Không ghi đè dữ liệu công khai" : "Đang kiểm tra"} · ${score.elapsed_ms} ms`}
      </Text>
    </View>
  );
}

export function DossierHistoryRow({
  item,
  selected,
  onSelect,
  onRequestDelete,
}: {
  readonly item: PrivateDossierSummaryItem;
  readonly selected: boolean;
  readonly onSelect: () => void;
  readonly onRequestDelete: () => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const palette = resolveQg1BadgePalette(item.qg1_status, colors);

  return (
    <Pressable
      testID={`s21-dossier-${item.dossier_id}`}
      accessibilityRole="button"
      accessibilityLabel={`Chọn hồ sơ ${sanitizeTextVi(item.company_name, "Doanh nghiệp")}`}
      accessibilityState={{ selected }}
      onPress={onSelect}
      style={({ pressed }) => [
        styles.subCard,
        {
          backgroundColor: pressed
            ? colors.surface.surfaceHover
            : selected
              ? colors.brand.accentSoft
              : colors.surface.surfaceMuted,
          borderColor: selected ? colors.brand.accentInk : colors.border.default,
          borderRadius: radius.md,
          padding: spacing[3],
          gap: spacing[2],
        },
      ]}
    >
      <View style={styles.rowBetween}>
        <View style={styles.flexOne}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.body.fontSize,
              fontWeight: "600",
            }}
          >
            {sanitizeTextVi(item.company_name, "Doanh nghiệp")}
          </Text>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {`${item.taxonomy_version} · Hết hạn lưu trữ ${formatDateVi(item.retention_expires_at)}`}
          </Text>
        </View>

        <View
          style={[
            styles.pill,
            {
              backgroundColor: palette.bg,
              borderRadius: radius.pill,
              paddingHorizontal: spacing[2],
              paddingVertical: 2,
            },
          ]}
        >
          <Text
            style={{
              color: palette.fg,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "700",
            }}
          >
            {item.qg1_status}
          </Text>
        </View>
      </View>

      <View style={styles.rowEnd}>
        <Button
          testID={`s21-delete-dossier-${item.dossier_id}`}
          title="Xóa hồ sơ"
          variant="ghost"
          size="sm"
          onPress={onRequestDelete}
        />
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
    minWidth: 0,
  },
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
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: 8,
  },
  rowEnd: {
    flexDirection: "row",
    justifyContent: "flex-end",
  },
  pill: {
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
