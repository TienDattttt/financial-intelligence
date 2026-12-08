import React, { useState } from "react";
import { Platform, Pressable, StyleSheet, Text, View } from "react-native";

import type {
  InterruptPayload,
  ResumeInvestigationRequest,
  UserRole,
} from "@/api/queries/forensic-agent-types";
import { AlertTriangleIcon, Button, FormField, PdplCheckbox } from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";
import {
  ESCALATION_CATEGORY_LABEL_VI,
  formatDateTimeVi,
  sanitizeForensicTextVi,
} from "./forensic-helpers";
import { decimalToPercentInput, validateStressInputs } from "./forensic-parsers";

function toggleNumericSign(raw: string): string {
  const cleaned = raw.trim().replace(/\u2212/g, "-");
  if (!cleaned || cleaned === "0") return "-";
  if (cleaned === "-") return "";
  if (cleaned.startsWith("-")) return cleaned.slice(1);
  if (cleaned.startsWith("+")) return `-${cleaned.slice(1)}`;
  return `-${cleaned}`;
}

export interface HitlReviewCardProps {
  readonly payload: InterruptPayload | null;
  readonly expiresAt?: string | null;
  readonly userRole: UserRole | null | undefined;
  readonly submitting: boolean;
  readonly errorMessage?: string | null;
  readonly inSheet?: boolean;
  readonly onSubmit: (request: ResumeInvestigationRequest) => void;
  readonly testID?: string;
}

export function HitlReviewCard({
  payload,
  expiresAt,
  userRole,
  submitting,
  errorMessage,
  inSheet = false,
  onSubmit,
  testID = "forensic-hitl-review-card",
}: HitlReviewCardProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const baseShocks = payload?.proposed_stress_shocks ?? null;
  const syncSignature = `${baseShocks?.revenue_shock_pct ?? 0}|${baseShocks?.gross_margin_shock_pp ?? 0}|${baseShocks?.interest_rate_shock_bps ?? 0}|${payload?.proposed_ops_escalation?.category ?? ""}`;

  const [prevSignature, setPrevSignature] = useState<string>(syncSignature);
  const [revenuePctText, setRevenuePctText] = useState<string>(() =>
    decimalToPercentInput(baseShocks?.revenue_shock_pct ?? 0),
  );
  const [grossMarginPpText, setGrossMarginPpText] = useState<string>(() =>
    decimalToPercentInput(baseShocks?.gross_margin_shock_pp ?? 0),
  );
  const [interestRateBpsText, setInterestRateBpsText] = useState<string>(() =>
    String(baseShocks?.interest_rate_shock_bps ?? 0),
  );
  const [approveEscalation, setApproveEscalation] = useState<boolean>(false);
  const [fieldErrors, setFieldErrors] = useState<{ rev?: string; gm?: string; rate?: string }>({});

  if (prevSignature !== syncSignature) {
    setPrevSignature(syncSignature);
    setRevenuePctText(decimalToPercentInput(baseShocks?.revenue_shock_pct ?? 0));
    setGrossMarginPpText(decimalToPercentInput(baseShocks?.gross_margin_shock_pp ?? 0));
    setInterestRateBpsText(String(baseShocks?.interest_rate_shock_bps ?? 0));
    setApproveEscalation(false);
    setFieldErrors({});
  }

  const isInternalOps = userRole === "INTERNAL_OPS";
  const canApproveEscalation = isInternalOps && Boolean(payload?.proposed_ops_escalation);
  const effectiveExpiry = expiresAt ?? payload?.awaiting_human_expires_at ?? null;
  // Android decimal-pad omits the '-' minus key on Gboard/Samsung; use default keyboard + ± toggle.
  const numKeyboardType = Platform.OS === "ios" ? "numbers-and-punctuation" : "default";

  const renderSignToggle = (
    btnTestID: string,
    label: string,
    setter: React.Dispatch<React.SetStateAction<string>>,
  ) => (
    <Pressable
      testID={btnTestID}
      disabled={submitting}
      accessibilityRole="button"
      accessibilityLabel={`Đổi dấu âm/dương cho ${label}`}
      onPress={() => setter((prev) => toggleNumericSign(prev))}
      style={({ pressed }) => [
        styles.signBtn,
        {
          backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted,
          borderColor: colors.border.strong,
          borderRadius: radius.sm,
        },
      ]}
    >
      <Text
        style={[
          TABULAR_NUMS_STYLE,
          {
            color: colors.brand.accentInk,
            fontFamily: typography.fontFamily.monoPrimary,
            fontSize: typography.scale.caption.fontSize,
            fontWeight: "700",
          },
        ]}
      >
        +/−
      </Text>
    </Pressable>
  );

  const handleApprove = () => {
    if (submitting) return;
    setFieldErrors({});
    onSubmit({
      action: "APPROVE",
      stress_overrides: null,
      approve_ops_qa_ticket: canApproveEscalation && approveEscalation,
    });
  };

  const handleAdjustStress = () => {
    if (submitting) return;
    const checked = validateStressInputs({
      revenuePctText,
      grossMarginPpText,
      interestRateBpsText,
      baseShocks,
    });
    if (!checked.ok) {
      setFieldErrors(checked.errors);
      return;
    }
    setFieldErrors({});
    onSubmit({
      action: "ADJUST_STRESS",
      stress_overrides: checked.params,
      approve_ops_qa_ticket: canApproveEscalation && approveEscalation,
    });
  };

  const handleCancel = () => {
    if (submitting) return;
    setFieldErrors({});
    onSubmit({ action: "CANCEL", stress_overrides: null, approve_ops_qa_ticket: false });
  };

  return (
    <View
      testID={testID}
      style={[styles.card, { backgroundColor: colors.surface.surface, borderColor: colors.risk.mid, borderRadius: radius.lg, padding: spacing[3], gap: spacing[3] }]}
    >
      <View style={[styles.headerRow, { gap: spacing[2] }]}>
        <AlertTriangleIcon size={18} color={colors.risk.mid} />
        <View style={styles.flexOne}>
          <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700" }}>
            Thẩm định chuyên viên (HITL)
          </Text>
          {effectiveExpiry ? (
            <Text
              testID="hitl-expiry-badge"
              style={[TABULAR_NUMS_STYLE, { color: colors.risk.mid, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }]}
            >
              {`Hết hạn chờ (24 giờ): ${formatDateTimeVi(effectiveExpiry)}`}
            </Text>
          ) : null}
        </View>
      </View>

      {payload?.preliminary_summary_vi ? (
        <View style={[styles.card, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing["2_5"], gap: spacing[1] }]}>
          <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }}>
            Tóm tắt sơ bộ đã kiểm chứng
          </Text>
          <Text selectable style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, lineHeight: typography.scale.bodyCompact.lineHeight }}>
            {sanitizeForensicTextVi(payload.preliminary_summary_vi)}
          </Text>
        </View>
      ) : null}

      <View style={{ gap: spacing[2] }}>
        <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.cardTitle.fontSize, fontWeight: "700" }}>
          Điều chỉnh tham số kịch bản sốc (tùy chọn)
        </Text>
        <FormField
          testID="hitl-input-revenue-pct"
          label="Biến động doanh thu (%)"
          value={revenuePctText}
          onChangeText={setRevenuePctText}
          keyboardType={numKeyboardType}
          monospace
          inSheet={inSheet}
          rightAction={renderSignToggle("hitl-toggle-sign-rev", "biến động doanh thu", setRevenuePctText)}
          placeholder="VD: -20"
          helperText="Phạm vi hợp lệ: −80% đến +50%"
          errorText={fieldErrors.rev}
        />
        <FormField
          testID="hitl-input-gm-pp"
          label="Biến động biên lợi nhuận gộp (điểm %)"
          value={grossMarginPpText}
          onChangeText={setGrossMarginPpText}
          keyboardType={numKeyboardType}
          monospace
          inSheet={inSheet}
          rightAction={renderSignToggle("hitl-toggle-sign-gm", "biến động biên gộp", setGrossMarginPpText)}
          placeholder="VD: -5"
          helperText="Phạm vi hợp lệ: −50 đến +20 điểm %"
          errorText={fieldErrors.gm}
        />
        <FormField
          testID="hitl-input-rate-bps"
          label="Biến động lãi suất (điểm cơ bản bps)"
          value={interestRateBpsText}
          onChangeText={setInterestRateBpsText}
          keyboardType={numKeyboardType}
          monospace
          inSheet={inSheet}
          rightAction={renderSignToggle("hitl-toggle-sign-rate", "biến động lãi suất", setInterestRateBpsText)}
          placeholder="VD: 250"
          helperText="Phạm vi hợp lệ: −500 đến +1.500 bps"
          errorText={fieldErrors.rate}
        />
      </View>

      {payload?.proposed_ops_escalation ? (
        <View style={[styles.card, { backgroundColor: colors.risk.midSoft, borderColor: colors.border.strong, borderRadius: radius.md, padding: spacing["2_5"], gap: spacing[1] }]}>
          <Text style={{ color: colors.risk.mid, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }}>
            {`Đề xuất chuyển cấp QA: ${ESCALATION_CATEGORY_LABEL_VI[payload.proposed_ops_escalation.category]}`}
          </Text>
          <Text selectable style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, lineHeight: typography.scale.bodyCompact.lineHeight }}>
            {sanitizeForensicTextVi(payload.proposed_ops_escalation.summary_vi)}
          </Text>
        </View>
      ) : null}

      {canApproveEscalation ? (
        <PdplCheckbox
          testID="hitl-approve-escalation-checkbox"
          checked={approveEscalation}
          onToggle={() => setApproveEscalation((prev) => !prev)}
          disabled={submitting}
          title="Phê duyệt tạo phiếu chuyển cấp QA vận hành"
          description="Chỉ quản trị vận hành nội bộ mới có quyền ghi nhận phiếu chuyển cấp vào hàng đợi QA."
        />
      ) : null}

      {errorMessage ? (
        <Text
          testID="hitl-error-message"
          accessibilityRole="alert"
          selectable
          style={{ color: colors.risk.high, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, lineHeight: typography.scale.caption.lineHeight }}
        >
          {sanitizeForensicTextVi(errorMessage, "Không thể gửi quyết định thẩm định. Vui lòng thử lại.")}
        </Text>
      ) : null}

      <View style={{ gap: spacing[2] }}>
        <Button
          testID="hitl-btn-approve"
          title="Phê duyệt kết quả điều tra"
          variant="primary"
          size="md"
          fullWidth
          loading={submitting}
          onPress={handleApprove}
        />
        <View style={[styles.secondaryRow, { gap: spacing[2] }]}>
          <Button
            testID="hitl-btn-adjust-stress"
            title="Chạy lại kịch bản sốc"
            variant="secondary"
            size="sm"
            disabled={submitting}
            onPress={handleAdjustStress}
            style={styles.flexOne}
          />
          <Button
            testID="hitl-btn-cancel"
            title="Hủy phiên"
            variant="destructive"
            size="sm"
            disabled={submitting}
            onPress={handleCancel}
          />
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  headerRow: { flexDirection: "row", alignItems: "flex-start" },
  secondaryRow: { flexDirection: "row", alignItems: "center" },
  signBtn: {
    borderWidth: 1,
    paddingHorizontal: 8,
    paddingVertical: 2,
    minHeight: 28,
    justifyContent: "center",
    alignItems: "center",
    borderCurve: "continuous",
  },
});
