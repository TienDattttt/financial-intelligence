import React from "react";
import { StyleSheet, Text, View } from "react-native";

import type {
  AtomicClaim,
  CertifiedForensicDossier,
  ExecutionMode,
} from "@/api/queries/forensic-agent-types";
import { CheckCircleIcon, LegalFooter } from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatDateVi } from "@/utils/format-vn";
import { AbstentionsSection, PdfExtractCard, Tt99BridgeCard } from "./dossier-sections";
import { StressSummaryCard } from "./stress-summary-card";
import {
  CLAIM_CATEGORY_LABEL_VI,
  VERIFIER_STATUS_META,
  formatClaimValueVi,
  formatExecutionModeLabelVi,
  sanitizeForensicTextVi,
  type SemanticTone,
} from "./forensic-helpers";

export function AtomicClaimsList({
  claims,
  headingPrefix = "Luận điểm định lượng đã chứng thực",
}: {
  readonly claims: readonly AtomicClaim[];
  readonly headingPrefix?: string;
}): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();
  if (claims.length === 0) return null;

  return (
    <View testID="forensic-claims-list" style={{ gap: spacing[2] }}>
      <Text
        style={{
          color: colors.ink.primary,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.sectionTitle.fontSize,
          fontWeight: "700",
        }}
      >
        {`${headingPrefix} (${claims.length})`}
      </Text>
      {claims.map((claim) => {
        const valText = formatClaimValueVi(claim.claimed_value, claim.unit, claim.metric_key);
        return (
          <View
            key={claim.claim_id}
            testID={`forensic-claim-${claim.claim_id}`}
            style={[
              styles.card,
              {
                backgroundColor: colors.surface.surface,
                borderColor: colors.border.default,
                borderRadius: radius.md,
                padding: spacing[3],
                gap: spacing[1],
              },
            ]}
          >
            <View style={[styles.claimTopRow, { gap: spacing[2] }]}>
              <Text
                style={{
                  color: colors.brand.accentInk,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "700",
                }}
              >
                {CLAIM_CATEGORY_LABEL_VI[claim.category] ?? "Chỉ tiêu phân tích"}
              </Text>
              {valText ? (
                <Text
                  selectable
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
                  {valText}
                </Text>
              ) : null}
            </View>
            <Text
              selectable
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                lineHeight: typography.scale.bodyCompact.lineHeight,
              }}
            >
              {sanitizeForensicTextVi(claim.statement_vi)}
            </Text>
            {claim.exact_quote_vi ? (
              <Text
                selectable
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  lineHeight: typography.scale.caption.lineHeight,
                  fontStyle: "italic",
                }}
              >
                {`“${sanitizeForensicTextVi(claim.exact_quote_vi)}”`}
              </Text>
            ) : null}
          </View>
        );
      })}
    </View>
  );
}

export interface DossierViewProps {
  readonly dossier: CertifiedForensicDossier;
  readonly executionMode?: ExecutionMode;
  readonly testID?: string;
}

export function DossierView({
  dossier,
  executionMode,
  testID = "forensic-dossier-view",
}: DossierViewProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const mode = executionMode ?? dossier.execution_mode;
  const verifierMeta = VERIFIER_STATUS_META[dossier.verifier_status];

  const tonePalette = (tone: SemanticTone) => {
    if (tone === "low") return { bg: colors.risk.lowSoft, fg: colors.risk.low };
    if (tone === "mid") return { bg: colors.risk.midSoft, fg: colors.risk.mid };
    if (tone === "high") return { bg: colors.risk.highSoft, fg: colors.risk.high };
    if (tone === "accent") return { bg: colors.brand.accentSoft, fg: colors.brand.accentInk };
    return { bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
  };

  const vColors = tonePalette(verifierMeta.tone);
  const mColors = tonePalette(mode === "DETERMINISTIC_ONLY" ? "mid" : "accent");

  return (
    <View testID={testID} style={{ gap: spacing[3] }}>
      <View style={[styles.badgeRow, { gap: spacing["1_5"] }]}>
        <View
          testID="forensic-verifier-badge"
          style={[styles.pill, { backgroundColor: vColors.bg, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: 3 }]}
        >
          <Text style={{ color: vColors.fg, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }}>
            {verifierMeta.labelVi}
          </Text>
        </View>

        <View
          testID="forensic-execution-mode-badge"
          style={[styles.pill, { backgroundColor: mColors.bg, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: 3 }]}
        >
          <Text style={{ color: mColors.fg, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }}>
            {formatExecutionModeLabelVi(mode)}
          </Text>
        </View>

        {dossier.as_of_date ? (
          <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
            {`Tại ngày ${formatDateVi(dossier.as_of_date)}`}
          </Text>
        ) : null}
      </View>

      <View
        testID="forensic-executive-summary"
        style={[styles.card, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing[3], gap: spacing["1_5"] }]}
      >
        <View style={[styles.sectionHead, { gap: spacing["1_5"] }]}>
          <CheckCircleIcon size={16} color={colors.brand.accentInk} />
          <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700" }}>
            Tóm tắt điều tra định lượng
          </Text>
        </View>
        <Text selectable style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.body.fontSize, lineHeight: typography.scale.body.lineHeight }}>
          {sanitizeForensicTextVi(dossier.executive_summary_vi)}
        </Text>
      </View>

      <Tt99BridgeCard bridge={dossier.tt99_bridge} assessmentVi={dossier.tt99_assessment_vi} />
      <StressSummaryCard
        reverseStressSummary={dossier.reverse_stress_summary}
        humanStressResult={dossier.human_stress_result}
      />

      <AtomicClaimsList claims={dossier.claims} />

      {dossier.pdf_extract ? <PdfExtractCard extract={dossier.pdf_extract} /> : null}
      <AbstentionsSection abstentions={dossier.abstentions} />

      {(() => {
        const cleanChecks = dossier.recommended_checks_vi
          .map((item) => sanitizeForensicTextVi(item, ""))
          .filter(Boolean);
        if (cleanChecks.length === 0) return null;
        return (
          <View style={[styles.card, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing[3], gap: spacing[1] }]}>
            <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.cardTitle.fontSize, fontWeight: "700" }}>
              Hạng mục cần đối chiếu tiếp theo
            </Text>
            {cleanChecks.map((item, idx) => (
              <Text key={idx} selectable style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, lineHeight: typography.scale.caption.lineHeight }}>
                {`• ${item}`}
              </Text>
            ))}
          </View>
        );
      })()}

      <LegalFooter showLaws testID="forensic-dossier-legal-footer" />
    </View>
  );
}

const styles = StyleSheet.create({
  badgeRow: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  pill: { borderCurve: "continuous" },
  card: { borderWidth: 1, borderCurve: "continuous" },
  sectionHead: { flexDirection: "row", alignItems: "center" },
  claimTopRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
});
