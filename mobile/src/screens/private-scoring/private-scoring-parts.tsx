import React, { useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type {
  PrivateDossierPreviewResponse,
  PrivateDossierSummaryItem,
  PrivateScoreResponse,
} from "@/api/queries/private-b2b-ops";
import { sanitizeTextVi } from "@/compliance/legal";
import { formatTaxonomyLabelVi } from "@/compliance/ratio-lineage-catalog";
import {
  Button,
  ChevronDownIcon,
  KpiMetricTile,
  NumericDirectInput,
  RiskTierBadge,
  TT99WarningBanner,
  useToast,
} from "@/components";
import { PrivateStressBarSvg } from "@/components/charts/usage-and-ops-charts-svg";
import { RedFlagAccordionRow } from "@/components/red-flag-accordion-row";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";

export interface PrivateShockDraft {
  readonly interestRateBps: number;
  readonly revenueShockPct: number;
  readonly grossMarginShockPp: number;
  readonly dsoShockDays: number;
  readonly dioShockDays: number;
}

const QG1_STATUS_LABELS_VI: Record<"PASS" | "WARNING" | "FAIL", string> = {
  PASS: "Đạt kiểm tra cân đối",
  WARNING: "Cảnh báo cân đối",
  FAIL: "Chưa đạt cân đối",
};

const SEVERITY_LABELS_VI: Record<string, string> = {
  CRITICAL: "Nghiêm trọng",
  HIGH: "Mức cao",
  MEDIUM: "Trung bình",
  LOW: "Thấp",
  WARNING: "Cảnh báo",
  INFO: "Thông tin",
};

const ML_MODE_LABELS_VI: Record<string, string> = {
  ACCOUNTING_ONLY_MODE: "Chỉ tiêu kế toán (chưa niêm yết)",
  FULL_ACCOUNTING_MARKET: "Đầy đủ kế toán & thị trường",
  HYBRID_MODE: "Kết hợp kế toán & thị trường",
};

const PRIVATE_ALTMAN_ZONE_LABELS_VI: Record<string, string> = {
  SAFE: "Vùng an toàn",
  SAFE_ZONE: "Vùng an toàn",
  GREY: "Vùng xám",
  GREY_ZONE: "Vùng xám",
  DISTRESS: "Vùng nguy cơ",
  DISTRESS_ZONE: "Vùng nguy cơ",
};

const BENEISH_FLAG_LABELS_VI: Record<string, string> = {
  LOW_RISK: "Bình thường",
  VALID: "Bình thường",
  HIGH_RISK: "Cảnh báo điều chỉnh LN",
  HIGH_MANIPULATION_RISK_SCREEN: "Cảnh báo điều chỉnh LN",
  INSUFFICIENT_HISTORY: "Thiếu chuỗi 2 năm",
};

const MISSING_MARKET_FEATURE_LABELS_VI: Record<string, string> = {
  market_cap: "Vốn hóa thị trường",
  market_cap_log: "Quy mô vốn hóa",
  merton_dtd: "Khoảng cách vỡ nợ Merton DTD",
  equity_volatility_1y: "Biến động cổ phiếu 1 năm",
  naive_edf: "Xác suất vỡ nợ cấu trúc (EDF)",
  pe_ttm: "Hệ số P/E thị trường",
  pb_ratio: "Hệ số P/B thị trường",
  tt96_late_filing: "Lịch sử chậm công bố BCTC (TT96)",
  regulatory_warning: "Diện cảnh báo / kiểm soát Sở GDCK",
  running_drawdown_pct: "Mức sụt giảm thị giá từ đỉnh",
};

const RISK_TIERS = ["R1", "R2", "R3", "R4", "R5"] as const;

function formatSeverityVi(raw: string | null | undefined): string {
  if (!raw) return "Cảnh báo";
  return SEVERITY_LABELS_VI[raw.trim().toUpperCase()] ?? "Cảnh báo";
}

function formatMlModeVi(raw: string | null | undefined): string {
  if (!raw) return "Chỉ tiêu kế toán";
  return ML_MODE_LABELS_VI[raw.trim().toUpperCase()] ?? "Định lượng theo BCTC";
}

function formatAltmanZoneVi(raw: string | null | undefined): string | undefined {
  if (!raw) return undefined;
  return PRIVATE_ALTMAN_ZONE_LABELS_VI[raw.trim().toUpperCase()];
}

function formatBeneishFlagVi(raw: string | null | undefined): string | undefined {
  if (!raw) return undefined;
  return BENEISH_FLAG_LABELS_VI[raw.trim().toUpperCase()] ?? "Đang kiểm tra";
}

function formatMissingMarketFeatureVi(raw: string): string {
  const key = raw.trim().toLowerCase();
  if (key in MISSING_MARKET_FEATURE_LABELS_VI) {
    return MISSING_MARKET_FEATURE_LABELS_VI[key];
  }
  if (key.includes("tt96") || key.includes("regulat")) {
    return "Dữ liệu công bố TT96 / Sở GDCK";
  }
  if (key.includes("merton") || key.includes("dtd")) {
    return "Khoảng cách vỡ nợ Merton DTD";
  }
  if (key.includes("market") || key.includes("price") || key.includes("vol")) {
    return "Dữ liệu giao dịch thị trường";
  }
  return "Chỉ tiêu thị trường niêm yết";
}

function resolveQg1BadgePalette(
  status: "PASS" | "WARNING" | "FAIL",
  colors: ReturnType<typeof useTheme>["colors"],
) {
  if (status === "PASS") return { bg: colors.risk.lowSoft, fg: colors.risk.low };
  if (status === "WARNING") return { bg: colors.risk.midSoft, fg: colors.risk.mid };
  return { bg: colors.risk.highSoft, fg: colors.risk.high };
}

export function Qg1VerificationCard({
  preview,
  scoring,
  shockDraft,
  onChangeShock,
  onScore,
}: {
  readonly preview: PrivateDossierPreviewResponse;
  readonly scoring: boolean;
  readonly shockDraft: PrivateShockDraft;
  readonly onChangeShock: (next: PrivateShockDraft) => void;
  readonly onScore: () => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [advancedShocksOpen, setAdvancedShocksOpen] = useState(false);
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
            {`${formatTaxonomyLabelVi(preview.taxonomy_version)} · ${preview.periods.length} kỳ · Lưu tối đa ${preview.retention_days} ngày`}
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
                {`${formatDateVi(item.period_end_date)} · ${formatSeverityVi(item.severity)}`}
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
                {sanitizeTextVi(item.message_vi, "Phát hiện chênh lệch cân đối kế toán BCTC.")}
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

      {/* PrivateScoreRequest Shock Controls */}
      {preview.qg1.can_score ? (
        <View testID="s21-shock-controls" style={{ gap: spacing[2] }}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "700",
            }}
          >
            Tham số kịch bản Stress-Test trước khi chấm điểm
          </Text>
          <NumericDirectInput
            testID="s21-shock-rate"
            label="Cú sốc lãi suất vay"
            value={shockDraft.interestRateBps}
            min={-500}
            max={1000}
            step={25}
            unit="bps"
            onChangeValue={(v) => onChangeShock({ ...shockDraft, interestRateBps: v })}
          />
          <NumericDirectInput
            testID="s21-shock-rev"
            label="Cú sốc doanh thu"
            value={shockDraft.revenueShockPct}
            min={-60}
            max={30}
            step={5}
            unit="%"
            onChangeValue={(v) => onChangeShock({ ...shockDraft, revenueShockPct: v })}
          />

          <Pressable
            testID="s21-shock-advanced-toggle"
            accessibilityRole="button"
            accessibilityLabel={`${advancedShocksOpen ? "Thu gọn" : "Mở"} tham số nâng cao Biên gộp, DSO và DIO`}
            accessibilityState={{ expanded: advancedShocksOpen }}
            onPress={() => setAdvancedShocksOpen((prev) => !prev)}
            style={[
              styles.subCard,
              styles.rowBetween,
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
                color: colors.brand.accentInk,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              {advancedShocksOpen
                ? "Ẩn tham số nâng cao (Biên gộp / DSO / DIO)"
                : "Mở rộng tham số nâng cao (Biên gộp / DSO / DIO)"}
            </Text>
            <ChevronDownIcon size={14} color={colors.brand.accentInk} />
          </Pressable>

          {advancedShocksOpen ? (
            <View style={{ gap: spacing[2] }}>
              <NumericDirectInput
                testID="s21-shock-gm"
                label="Cú sốc biên lợi nhuận gộp"
                value={shockDraft.grossMarginShockPp}
                min={-20}
                max={10}
                step={1}
                unit="đ%"
                onChangeValue={(v) => onChangeShock({ ...shockDraft, grossMarginShockPp: v })}
              />
              <NumericDirectInput
                testID="s21-shock-dso"
                label="Tăng số ngày phải thu (DSO)"
                value={shockDraft.dsoShockDays}
                min={-30}
                max={90}
                step={5}
                unit="ngày"
                onChangeValue={(v) => onChangeShock({ ...shockDraft, dsoShockDays: v })}
              />
              <NumericDirectInput
                testID="s21-shock-dio"
                label="Tăng số ngày tồn kho (DIO)"
                value={shockDraft.dioShockDays}
                min={-30}
                max={90}
                step={5}
                unit="ngày"
                onChangeValue={(v) => onChangeShock({ ...shockDraft, dioShockDays: v })}
              />
            </View>
          ) : null}
        </View>
      ) : null}

      <Button
        testID="s21-score-btn"
        title={
          preview.qg1.can_score
            ? "Chấm điểm rủi ro & Stress-test"
            : "Không thể chấm điểm (chưa đạt kiểm tra cân đối BCTC)"
        }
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
  const { showToast } = useToast();
  const ml = score.ml_assessment;
  const activeTier = ml.risk_tier?.trim().toUpperCase() ?? null;

  const coreRatios = [
    {
      key: "roa",
      label: "ROA",
      value: formatPercentVi(score.ratios?.roa, { decimals: 1 }),
    },
    {
      key: "roe",
      label: "ROE",
      value: formatPercentVi(score.ratios?.roe_total ?? score.ratios?.roe_parent, { decimals: 1 }),
    },
    {
      key: "de",
      label: "Nợ / VCSH (D/E)",
      value: formatMultipleVi(score.ratios?.debt_to_equity, 2),
    },
    {
      key: "icr",
      label: "Khả năng trả lãi (ICR)",
      value: formatMultipleVi(
        score.ratios?.interest_coverage ?? score.stress_test.baseline_interest_coverage,
        2,
      ),
    },
  ];

  const missingFeaturesVi = Array.from(
    new Set((ml.missing_market_tt96_features ?? []).map(formatMissingMarketFeatureVi)),
  );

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
            {`Chế độ: ${formatMlModeVi(ml.ml_mode)} · Kỳ ${formatDateVi(score.scored_period_end_date)}`}
          </Text>
        </View>
        {ml.risk_tier ? <RiskTierBadge tier={ml.risk_tier} /> : null}
      </View>

      {/* Visual R1–R5 Position Bar */}
      <View testID="s21-risk-tier-bar" style={[styles.tierTrack, { gap: spacing[1] }]}>
        {RISK_TIERS.map((tier) => {
          const isCurrent = activeTier === tier;
          const toneColor =
            tier === "R1" || tier === "R2"
              ? colors.risk.low
              : tier === "R3"
                ? colors.risk.mid
                : colors.risk.high;
          return (
            <View
              key={tier}
              style={[
                styles.tierSegment,
                {
                  backgroundColor: isCurrent ? toneColor : colors.surface.surfaceMuted,
                  borderColor: isCurrent ? toneColor : colors.border.default,
                  borderRadius: radius.sm,
                  paddingVertical: spacing[1],
                },
              ]}
            >
              <Text
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: isCurrent ? colors.brand.primaryForeground : colors.ink.subtle,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: isCurrent ? "700" : "500",
                  },
                ]}
              >
                {tier}
              </Text>
            </View>
          );
        })}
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
          deltaText={formatAltmanZoneVi(score.classical.altman_zone)}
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
        <KpiMetricTile
          testID="s21-beneish-kpi"
          label="Beneish M8-Score"
          value={formatNumberVi(score.classical.beneish_m8_score, 2)}
          deltaText={formatBeneishFlagVi(score.classical.beneish_flag)}
          style={styles.kpiHalf}
        />
        <KpiMetricTile
          label="Thanh toán hiện hành"
          value={formatMultipleVi(score.ratios?.current_ratio, 2)}
          style={styles.kpiHalf}
        />
      </View>

      {/* Layer 4A Ratios Grid */}
      <View
        testID="s21-layer4a-ratios"
        style={[
          styles.subCard,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderColor: colors.border.default,
            borderRadius: radius.md,
            padding: spacing[3],
            gap: spacing[2],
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
          Chỉ số tài chính cốt lõi (Lớp 4A)
        </Text>
        <View style={[styles.kpiGrid, { gap: spacing[2] }]}>
          {coreRatios.map((r) => (
            <View
              key={r.key}
              style={[
                styles.ratioCell,
                {
                  backgroundColor: colors.surface.surface,
                  borderColor: colors.border.default,
                  borderRadius: radius.sm,
                  padding: spacing[2],
                },
              ]}
            >
              <Text
                style={{
                  color: colors.ink.subtle,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                }}
              >
                {r.label}
              </Text>
              <Text
                selectable
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.label.fontSize,
                    fontWeight: "700",
                  },
                ]}
              >
                {r.value}
              </Text>
            </View>
          ))}
        </View>
      </View>

      {/* Stress-Test + DuPont SVG Visual */}
      <View
        style={[
          styles.subCard,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderColor: colors.border.default,
            borderRadius: radius.md,
            padding: spacing[3],
            gap: spacing[2],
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
        <PrivateStressBarSvg stress={score.stress_test} dupont={score.dupont} />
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
          {`ICR: ${formatMultipleVi(score.stress_test.baseline_interest_coverage)} → ${formatMultipleVi(score.stress_test.stressed_interest_coverage)} · EBIT: ${formatVndBillionsVi(score.stress_test.baseline_ebit_vnd, { withUnit: true })} → ${formatVndBillionsVi(score.stress_test.stressed_ebit_vnd, { withUnit: true })}`}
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

      {missingFeaturesVi.length > 0 ? (
        <View testID="s21-missing-market-features" style={{ gap: spacing[1] }}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "600",
            }}
          >
            Chỉ tiêu thị trường / TT96 không áp dụng cho doanh nghiệp chưa niêm yết:
          </Text>
          <View style={[styles.chipRow, { gap: spacing[1] }]}>
            {missingFeaturesVi.map((label) => (
              <View
                key={label}
                style={[
                  styles.pill,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderWidth: 1,
                    borderRadius: radius.pill,
                    paddingHorizontal: spacing[2],
                    paddingVertical: 2,
                  },
                ]}
              >
                <Text
                  style={{
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                  }}
                >
                  {label}
                </Text>
              </View>
            ))}
          </View>
        </View>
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
            <RedFlagAccordionRow
              key={`${rf.flag_code}-${idx}`}
              testID={`s21-red-flag-${rf.flag_code}-${idx}`}
              flag={{ ...rf, filing_id: null }}
              onInspectSource={() => {
                showToast(
                  "Bằng chứng trích xuất trực tiếp từ tệp BCTC .xlsx tải lên trong phiên cô lập.",
                  "info",
                );
              }}
            />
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
        {score.ducklake_contaminated === false && score.ml_labels_modified === false
          ? "Xử lý cô lập: không lưu vào dữ liệu thị trường công khai."
          : "Đang kiểm tra trạng thái xử lý cô lập."}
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
            {`${formatTaxonomyLabelVi(item.taxonomy_version)} · Hết hạn lưu trữ ${formatDateVi(item.retention_expires_at)}`}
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
            {QG1_STATUS_LABELS_VI[item.qg1_status]}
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
    alignItems: "center",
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
  chipRow: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  tierTrack: {
    flexDirection: "row",
    alignItems: "center",
  },
  tierSegment: {
    flex: 1,
    borderWidth: 1,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
  kpiGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  kpiHalf: {
    flexGrow: 1,
    minWidth: "46%",
  },
  ratioCell: {
    flexGrow: 1,
    minWidth: "46%",
    borderWidth: 1,
    borderCurve: "continuous",
    gap: 2,
  },
});
