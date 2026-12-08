import React from "react";
import { Linking, Pressable, StyleSheet, Text, View } from "react-native";

import type { AbstentionItem, PdfForensicExtract } from "@/api/queries/forensic-agent-types";
import { AlertTriangleIcon, FileCheckIcon, useToast } from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatMultipleVi, formatNumberVi, formatVndBillionsVi } from "@/utils/format-vn";
import {
  formatAbstentionDetailVi,
  formatAbstentionDomainVi,
  formatAbstentionReasonVi,
  formatPdfDocTypeVi,
  isAllowedForensicPdfUrl,
  sanitizeForensicTextVi,
} from "./forensic-helpers";

function readRecord(
  obj: Readonly<Record<string, unknown>> | null | undefined,
  key: string,
): Readonly<Record<string, unknown>> | null {
  if (!obj) return null;
  const val = obj[key];
  return typeof val === "object" && val !== null && !Array.isArray(val)
    ? (val as Readonly<Record<string, unknown>>)
    : null;
}

function readNum(obj: Readonly<Record<string, unknown>> | null | undefined, key: string): number | null {
  if (!obj) return null;
  const val = obj[key];
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

export function Tt99BridgeCard({
  bridge,
  assessmentVi,
}: {
  readonly bridge: Readonly<Record<string, unknown>> | null | undefined;
  readonly assessmentVi?: string | null;
}): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();
  const current = readRecord(bridge, "current") ?? bridge;
  const deltas = readRecord(bridge, "deltas");

  const pureCashRatio = readNum(current, "pure_cash_ratio");
  const canonicalCashRatio = readNum(current, "canonical_cash_ratio") ?? readNum(current, "cash_ratio");
  const netDebtPureCash = readNum(current, "net_debt_pure_cash_vnd") ?? readNum(current, "net_debt_pure_cash");
  const netDebtGap = readNum(current, "net_debt_gap_vnd") ?? readNum(current, "net_debt_pure_cash_delta");
  const stInvDelta = readNum(deltas, "st_investments_delta_vnd");
  const rawCompNote = typeof bridge?.comparability_note_vi === "string" ? bridge.comparability_note_vi : null;
  const compNote = rawCompNote ? sanitizeForensicTextVi(rawCompNote, "") : "";
  const cleanAssessment = assessmentVi ? sanitizeForensicTextVi(assessmentVi, "") : "";

  const metrics: readonly { readonly label: string; readonly value: string }[] = [
    ...(pureCashRatio !== null ? [{ label: "Tỷ số tiền mặt thuần", value: formatMultipleVi(pureCashRatio, 2) }] : []),
    ...(canonicalCashRatio !== null ? [{ label: "Tỷ số tiền mặt chuẩn", value: formatMultipleVi(canonicalCashRatio, 2) }] : []),
    ...(netDebtPureCash !== null
      ? [{ label: "Nợ ròng tiền mặt thuần", value: formatVndBillionsVi(netDebtPureCash, { withUnit: true, decimals: 1, zeroAsZero: true }) }]
      : []),
    ...(netDebtGap !== null
      ? [{ label: "Chênh lệch nợ ròng TT99", value: formatVndBillionsVi(netDebtGap, { withUnit: true, decimals: 1, zeroAsZero: true }) }]
      : []),
    ...(stInvDelta !== null
      ? [{ label: "Biến động đầu tư ngắn hạn", value: formatVndBillionsVi(stInvDelta, { withUnit: true, decimals: 1, zeroAsZero: true }) }]
      : []),
  ];

  if (!cleanAssessment && !compNote && metrics.length === 0) {
    return null;
  }

  return (
    <View
      testID="forensic-tt99-bridge-card"
      style={[
        styles.card,
        { backgroundColor: colors.risk.midSoft, borderColor: colors.border.strong, borderRadius: radius.lg, padding: spacing[3], gap: spacing[2] },
      ]}
    >
      <Text style={{ color: colors.risk.mid, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.cardTitle.fontSize, fontWeight: "700" }}>
        Đối chiếu tiền mặt thuần (Thông tư 99/2025/TT-BTC)
      </Text>
      {cleanAssessment ? (
        <Text selectable style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, lineHeight: typography.scale.bodyCompact.lineHeight }}>
          {cleanAssessment}
        </Text>
      ) : null}
      {metrics.length > 0 ? (
        <View style={[styles.metricRow, { gap: spacing[2] }]}>
          {metrics.map((m) => (
            <View key={m.label} style={styles.metricCell}>
              <Text style={{ color: colors.ink.muted, fontSize: typography.scale.caption.fontSize }}>{m.label}</Text>
              <Text
                selectable
                style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.monoCell.fontSize, fontWeight: "700" }]}
              >
                {m.value}
              </Text>
            </View>
          ))}
        </View>
      ) : null}
      {compNote ? (
        <Text selectable style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, lineHeight: typography.scale.caption.lineHeight }}>
          {compNote}
        </Text>
      ) : null}
    </View>
  );
}

export function PdfExtractCard({ extract }: { readonly extract: PdfForensicExtract }): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const safePdfUrl = extract.source_url && isAllowedForensicPdfUrl(extract.source_url) ? extract.source_url.trim() : null;

  const handleOpenSource = () => {
    if (!safePdfUrl || !isAllowedForensicPdfUrl(safePdfUrl)) return;
    void Linking.openURL(safePdfUrl).catch(() => {
      showToast("Không thể mở liên kết tài liệu trên thiết bị này.", "error");
    });
  };

  return (
    <View
      testID="forensic-pdf-extract-card"
      style={[
        styles.card,
        { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing[3], gap: spacing[2] },
      ]}
    >
      <View style={[styles.sectionHead, { gap: spacing["1_5"] }]}>
        <FileCheckIcon size={16} color={colors.brand.accentInk} />
        <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.cardTitle.fontSize, fontWeight: "700", flex: 1 }}>
          {formatPdfDocTypeVi(extract.doc_type)}
        </Text>
        {extract.routed_pages.length > 0 ? (
          <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
            {`Trang ${extract.routed_pages.join(", ")}`}
          </Text>
        ) : null}
      </View>

      {extract.quotes.map((q, idx) => (
        <View
          key={`${q.page_number}-${idx}`}
          style={[
            styles.card,
            {
              backgroundColor: q.contradicts_numeric_ledger ? colors.risk.highSoft : colors.surface.surfaceMuted,
              borderColor: q.contradicts_numeric_ledger ? colors.risk.high : colors.border.default,
              borderRadius: radius.md,
              padding: spacing[2],
              gap: 4,
            },
          ]}
        >
          {q.topic ? (
            <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }}>
              {formatPdfDocTypeVi(q.topic)}
            </Text>
          ) : null}
          <Text selectable style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, lineHeight: typography.scale.bodyCompact.lineHeight }}>
            {`Trang ${formatNumberVi(q.page_number, 0)}: “${sanitizeForensicTextVi(q.exact_quote_vi)}”`}
          </Text>
          {q.contradicts_numeric_ledger ? (
            <Text style={{ color: colors.risk.high, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }}>
              Lưu ý: Có điểm khác biệt so với số liệu báo cáo tài chính
            </Text>
          ) : null}
        </View>
      ))}

      {safePdfUrl ? (
        <Pressable
          testID="forensic-pdf-open-link"
          onPress={handleOpenSource}
          accessibilityRole="link"
          accessibilityLabel="Mở tài liệu công bố gốc trên trang nguồn xác thực"
          style={({ pressed }) => [
            styles.linkBtn,
            { backgroundColor: pressed ? colors.surface.surfaceHover : colors.brand.accentSoft, borderRadius: radius.md, paddingHorizontal: spacing[3] },
          ]}
        >
          <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "600" }}>
            Mở tài liệu gốc xác thực
          </Text>
        </Pressable>
      ) : null}
    </View>
  );
}

export function AbstentionsSection({
  abstentions,
}: {
  readonly abstentions: readonly AbstentionItem[];
}): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();
  if (abstentions.length === 0) return null;

  return (
    <View
      testID="forensic-abstentions-section"
      style={[
        styles.card,
        { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing[3], gap: spacing["1_5"] },
      ]}
    >
      <View style={[styles.sectionHead, { gap: spacing["1_5"] }]}>
        <AlertTriangleIcon size={15} color={colors.risk.mid} />
        <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.cardTitle.fontSize, fontWeight: "700" }}>
          Các phần dữ liệu bảo lưu do thiếu nguồn
        </Text>
      </View>
      {abstentions.map((abs, idx) => (
        <View key={`${abs.domain}-${idx}`} style={{ gap: 2 }}>
          <Text
            style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }}
          >
            {`• ${formatAbstentionDomainVi(abs.domain)} · ${formatAbstentionReasonVi(abs.reason_code)}`}
          </Text>
          <Text
            selectable
            style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, lineHeight: typography.scale.caption.lineHeight }}
          >
            {formatAbstentionDetailVi(abs.domain, abs.reason_code, abs.detail_vi)}
          </Text>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { borderWidth: 1, borderCurve: "continuous" },
  sectionHead: { flexDirection: "row", alignItems: "center" },
  metricRow: { flexDirection: "row", flexWrap: "wrap" },
  metricCell: { minWidth: 110, flex: 1 },
  linkBtn: { minHeight: 44, justifyContent: "center", alignItems: "center", borderCurve: "continuous" },
});
