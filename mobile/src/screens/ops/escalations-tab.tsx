import React, { useCallback, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useRouter, type Href } from "expo-router";

import {
  useForensicEscalationsQuery,
  useUpdateForensicEscalationMutation,
  type EscalationPatchStatus,
  type EscalationStatus,
  type OpsEscalationItem,
} from "@/api/queries/forensic-agent";
import { Button, EmptyState, ErrorRetry, FormField, SkeletonShimmer, useToast } from "@/components";
import {
  ESCALATION_CATEGORY_LABEL_VI,
  ESCALATION_STATUS_META,
  containsRestrictedComplianceWordingVi,
  formatDateTimeVi,
  formatForensicErrorVi,
  sanitizeForensicTextVi,
  type SemanticTone,
} from "@/screens/forensic/forensic-helpers";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";

type EscalationStatusFilter = EscalationStatus | null;

const ESCALATION_FILTERS: readonly { readonly value: EscalationStatusFilter; readonly label: string }[] = [
  { value: null, label: "Tất cả" },
  { value: "OPEN", label: "Chờ tiếp nhận" },
  { value: "ACKNOWLEDGED", label: "Đã tiếp nhận" },
  { value: "CLOSED", label: "Đã đóng" },
];

export interface EscalationsTabProps {
  readonly enabled: boolean;
}

export function EscalationsTab({ enabled }: EscalationsTabProps): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const [statusFilter, setStatusFilter] = useState<EscalationStatusFilter>(null);
  const [notesById, setNotesById] = useState<Record<string, string>>({});
  const [pendingEscalationId, setPendingEscalationId] = useState<string | null>(null);

  const escalationsQuery = useForensicEscalationsQuery(
    { status: statusFilter, limit: 30, offset: 0 },
    { enabled },
  );
  const patchMutation = useUpdateForensicEscalationMutation();

  const tonePalette = (tone: SemanticTone) => {
    if (tone === "low") return { bg: colors.risk.lowSoft, fg: colors.risk.low };
    if (tone === "mid") return { bg: colors.risk.midSoft, fg: colors.risk.mid };
    if (tone === "high") return { bg: colors.risk.highSoft, fg: colors.risk.high };
    return { bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
  };

  const handlePatch = useCallback(
    async (item: OpsEscalationItem, nextStatus: EscalationPatchStatus) => {
      if (pendingEscalationId !== null) return;
      const hasDraft = Object.prototype.hasOwnProperty.call(notesById, item.escalation_id);
      const rawNote = hasDraft ? notesById[item.escalation_id] : (item.resolution_note ?? "");
      const cleanNote = rawNote.trim().slice(0, 1000);
      const sanitizedNote = cleanNote ? sanitizeForensicTextVi(cleanNote, "") : null;
      if (cleanNote && (containsRestrictedComplianceWordingVi(cleanNote) || !sanitizedNote)) {
        showToast(
          "Ghi chú chứa cụm từ không phù hợp quy định công bố thông tin. Vui lòng điều chỉnh trước khi gửi.",
          "error",
        );
        return;
      }
      const note = sanitizedNote;
      setPendingEscalationId(item.escalation_id);
      try {
        await patchMutation.mutateAsync({
          escalationId: item.escalation_id,
          payload: { status: nextStatus, resolution_note: note },
        });
        showToast(
          nextStatus === "ACKNOWLEDGED" ? "Đã tiếp nhận phiếu chuyển cấp." : "Đã đóng phiếu chuyển cấp.",
          "success",
        );
      } catch (err) {
        showToast(formatForensicErrorVi(err), "error");
      } finally {
        setPendingEscalationId(null);
      }
    },
    [notesById, patchMutation, pendingEscalationId, showToast],
  );

  const items = escalationsQuery.data?.items ?? [];

  return (
    <View testID="s25-escalations-panel" style={{ gap: spacing[3] }}>
      <View style={[styles.chipRow, { gap: spacing["1_5"] }]}>
        {ESCALATION_FILTERS.map((opt) => {
          const active = statusFilter === opt.value;
          return (
            <Pressable
              key={opt.value ?? "ALL"}
              testID={`s25-escalation-filter-${opt.value ?? "ALL"}`}
              accessibilityRole="button"
              accessibilityLabel={`Lọc phiếu chuyển cấp: ${opt.label}`}
              accessibilityState={{ selected: active }}
              onPress={() => setStatusFilter(opt.value)}
              style={[
                styles.chip,
                {
                  backgroundColor: active ? colors.brand.accentSoft : colors.surface.surfaceMuted,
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
                {opt.label}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {escalationsQuery.isLoading && !escalationsQuery.data ? (
        <SkeletonShimmer height={120} />
      ) : escalationsQuery.isError ? (
        <ErrorRetry
          message={formatForensicErrorVi(escalationsQuery.error)}
          onRetry={() => {
            void escalationsQuery.refetch();
          }}
        />
      ) : items.length === 0 ? (
        <EmptyState
          testID="s25-escalations-empty"
          title="Chưa có phiếu chuyển cấp AI"
          description="Các đề xuất chuyển cấp được quản trị viên phê duyệt qua HITL sẽ xuất hiện tại đây."
        />
      ) : (
        items.map((item) => {
          const statusMeta = ESCALATION_STATUS_META[item.status];
          const sColors = tonePalette(statusMeta.tone);
          const hasDraft = Object.prototype.hasOwnProperty.call(notesById, item.escalation_id);
          const draftNote = hasDraft ? notesById[item.escalation_id] : (item.resolution_note ?? "");
          const isThisPending = pendingEscalationId === item.escalation_id;
          return (
            <View
              key={item.escalation_id}
              testID={`s25-escalation-card-${item.escalation_id}`}
              style={[
                styles.card,
                {
                  backgroundColor: colors.surface.surface,
                  borderColor: colors.border.default,
                  borderRadius: radius.lg,
                  padding: spacing[3],
                  gap: spacing[2],
                },
              ]}
            >
              <View style={[styles.rowBetween, { gap: spacing[2] }]}>
                <View style={[styles.badgeRow, { gap: spacing["1_5"] }]}>
                  <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }]}>
                    {item.ticker}
                  </Text>
                  <View style={[styles.pill, { backgroundColor: sColors.bg, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: 2 }]}>
                    <Text style={{ color: sColors.fg, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }}>
                      {statusMeta.labelVi}
                    </Text>
                  </View>
                </View>
                <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
                  {formatDateTimeVi(item.created_at)}
                </Text>
              </View>

              <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "600" }}>
                {ESCALATION_CATEGORY_LABEL_VI[item.category]}
              </Text>
              <Text selectable style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, lineHeight: typography.scale.bodyCompact.lineHeight }}>
                {sanitizeForensicTextVi(item.summary_vi)}
              </Text>

              {item.status !== "CLOSED" ? (
                <>
                  <FormField
                    testID={`s25-escalation-note-${item.escalation_id}`}
                    label="Ghi chú xử lý"
                    value={draftNote}
                    maxLength={1000}
                    onChangeText={(txt) =>
                      setNotesById((prev) => ({ ...prev, [item.escalation_id]: txt }))
                    }
                    placeholder="Nhập ghi chú đối chiếu nội bộ (tối đa 1.000 ký tự)..."
                  />
                  <View style={[styles.actionRow, { gap: spacing[2] }]}>
                    {item.status === "OPEN" ? (
                      <Button
                        testID={`s25-escalation-ack-${item.escalation_id}`}
                        title="Tiếp nhận"
                        variant="secondary"
                        size="sm"
                        loading={isThisPending}
                        disabled={pendingEscalationId !== null && !isThisPending}
                        onPress={() => {
                          void handlePatch(item, "ACKNOWLEDGED");
                        }}
                        style={styles.flexOne}
                      />
                    ) : null}
                    <Button
                      testID={`s25-escalation-close-${item.escalation_id}`}
                      title="Đóng phiếu"
                      variant="primary"
                      size="sm"
                      loading={isThisPending}
                      disabled={pendingEscalationId !== null && !isThisPending}
                      onPress={() => {
                        void handlePatch(item, "CLOSED");
                      }}
                      style={styles.flexOne}
                    />
                  </View>
                </>
              ) : item.resolution_note ? (
                <Text selectable style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>
                  {`Kết luận xử lý: ${sanitizeForensicTextVi(item.resolution_note)}`}
                </Text>
              ) : null}

              <Button
                testID={`s25-escalation-open-run-${item.escalation_id}`}
                title="Xem phiên điều tra gốc"
                variant="ghost"
                size="sm"
                onPress={() => router.push(`/investigations/${encodeURIComponent(item.run_id)}` as Href)}
              />
            </View>
          );
        })
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  chipRow: { flexDirection: "row", flexWrap: "wrap" },
  chip: { borderWidth: 1, borderCurve: "continuous", minHeight: 36, justifyContent: "center" },
  card: { borderWidth: 1, borderCurve: "continuous" },
  rowBetween: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  badgeRow: { flexDirection: "row", alignItems: "center", flexWrap: "wrap" },
  pill: { borderCurve: "continuous" },
  actionRow: { flexDirection: "row", alignItems: "center" },
});
