import React, { useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type {
  AuditLogItemResponse,
  AuditQuarantineItem,
  HitlFeedbackRequest,
  HitlSummaryResponse,
  OpsQuarantineTicketItem,
} from "@/api/queries/private-b2b-ops";
import { sanitizeTextVi } from "@/compliance/legal";
import { Button, EmptyState, FormField, KpiMetricTile } from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatIntegerVi,
  formatPercentVi,
} from "@/utils/format-vn";

const STATUS_LABELS_VI: Record<OpsQuarantineTicketItem["status"], string> = {
  OPEN: "Mới mở",
  IN_REVIEW: "Đang xử lý",
  RESOLVED: "Đã giải quyết",
};

const VERDICT_OPTIONS: readonly {
  readonly value: HitlFeedbackRequest["verdict"];
  readonly label: string;
}[] = [
  { value: "CONFIRMED_RISK", label: "Xác nhận rủi ro" },
  { value: "BENIGN_DOMAIN_EXCEPTION", label: "Ngoại lệ đặc thù ngành" },
];

export function QaTicketCard({
  ticket,
  busy,
  onAssignSelf,
  onSubmitRevision,
  onDecision,
}: {
  readonly ticket: OpsQuarantineTicketItem;
  readonly busy: boolean;
  readonly onAssignSelf: (ticketId: string, note: string) => void;
  readonly onSubmitRevision: (ticketId: string, reason: string, sourceUrl: string) => void;
  readonly onDecision: (
    ticketId: string,
    decision: "APPROVE_REINGEST" | "KEEP_QUARANTINED",
    note: string,
  ) => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [expanded, setExpanded] = useState(false);
  const [noteInput, setNoteInput] = useState(ticket.root_cause_note || "");
  const [revisionReason, setRevisionReason] = useState("");
  const [revisionUrl, setRevisionUrl] = useState("");

  const statusColor =
    ticket.status === "RESOLVED"
      ? colors.risk.low
      : ticket.status === "IN_REVIEW"
        ? colors.risk.mid
        : colors.risk.high;

  return (
    <View
      testID={`s25-ticket-${ticket.ticket_id}`}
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
      <View style={styles.rowBetween}>
        <View style={styles.flexOne}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.body.fontSize,
              fontWeight: "700",
            }}
          >
            {`${ticket.ticker} · ${formatDateVi(ticket.period_end_date)} (${ticket.statement_scope})`}
          </Text>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {`${ticket.taxonomy_version} · Mức ${ticket.severity} · Bản sửa #${ticket.latest_revision_no}`}
          </Text>
        </View>

        <Text
          style={{
            color: statusColor,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            fontWeight: "700",
          }}
        >
          {STATUS_LABELS_VI[ticket.status]}
        </Text>
      </View>

      {ticket.root_cause_note ? (
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
          }}
        >
          {`Ghi chú: ${sanitizeTextVi(ticket.root_cause_note)}`}
        </Text>
      ) : null}

      <View style={[styles.rowGap, { gap: spacing[2] }]}>
        <Button
          testID={`s25-assign-${ticket.ticket_id}`}
          title="Nhận xử lý"
          variant="secondary"
          size="sm"
          disabled={busy}
          onPress={() => onAssignSelf(ticket.ticket_id, noteInput.trim() || "Nhận rà soát QA")}
          style={styles.flexOne}
        />
        <Button
          testID={`s25-toggle-actions-${ticket.ticket_id}`}
          title={expanded ? "Thu gọn" : "Hiệu chỉnh & Quyết định"}
          variant="ghost"
          size="sm"
          onPress={() => setExpanded((prev) => !prev)}
          style={styles.flexOne}
        />
      </View>

      {expanded ? (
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
          <FormField
            testID={`s25-note-${ticket.ticket_id}`}
            label="Ghi chú nguyên nhân / quyết định"
            value={noteInput}
            onChangeText={setNoteInput}
            placeholder="Nhập mô tả chênh lệch hoặc kết luận rà soát"
          />

          <FormField
            testID={`s25-revision-reason-${ticket.ticket_id}`}
            label="Lý do gửi bản chỉnh sửa (tuỳ chọn)"
            value={revisionReason}
            onChangeText={setRevisionReason}
            placeholder="Bổ sung phụ lục kiểm toán"
          />

          <FormField
            testID={`s25-revision-url-${ticket.ticket_id}`}
            label="URL nguồn đối chiếu (tuỳ chọn)"
            value={revisionUrl}
            onChangeText={setRevisionUrl}
            placeholder="https://..."
            autoCapitalize="none"
          />

          <Button
            testID={`s25-submit-revision-${ticket.ticket_id}`}
            title="Gửi bản chỉnh sửa"
            variant="secondary"
            size="sm"
            disabled={busy || !revisionReason.trim()}
            onPress={() =>
              onSubmitRevision(ticket.ticket_id, revisionReason.trim(), revisionUrl.trim())
            }
          />

          <View style={[styles.rowGap, { gap: spacing[2] }]}>
            <Button
              testID={`s25-approve-${ticket.ticket_id}`}
              title="Duyệt tái nạp"
              variant="primary"
              size="sm"
              disabled={busy}
              onPress={() =>
                onDecision(
                  ticket.ticket_id,
                  "APPROVE_REINGEST",
                  noteInput.trim() || "Đã xác minh số liệu hợp lệ",
                )
              }
              style={styles.flexOne}
            />
            <Button
              testID={`s25-keep-quarantined-${ticket.ticket_id}`}
              title="Giữ cách ly"
              variant="destructive"
              size="sm"
              disabled={busy}
              onPress={() =>
                onDecision(
                  ticket.ticket_id,
                  "KEEP_QUARANTINED",
                  noteInput.trim() || "Giữ cách ly do thiếu cân đối",
                )
              }
              style={styles.flexOne}
            />
          </View>
        </View>
      ) : null}
    </View>
  );
}

export function QuarantineListView({
  items,
  total,
}: {
  readonly items: readonly AuditQuarantineItem[];
  readonly total: number;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  if (items.length === 0) {
    return (
      <EmptyState
        testID="s25-quarantine-empty"
        title="Không có hồ sơ cách ly"
        description="Tất cả báo cáo trong kỳ hiện hành đã vượt qua cổng kiểm tra chất lượng."
      />
    );
  }

  return (
    <View testID="s25-quarantine-list" style={{ gap: spacing[2] }}>
      <Text
        style={{
          color: colors.ink.muted,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.caption.fontSize,
        }}
      >
        {`Tổng số bản ghi cách ly: ${formatIntegerVi(total)}`}
      </Text>
      {items.map((item, idx) => (
        <View
          key={`${item.filing_id}-${item.rule_code}-${idx}`}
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
                fontSize: typography.scale.label.fontSize,
                fontWeight: "700",
              }}
            >
              {`${item.filing_id} · ${item.statement_scope}`}
            </Text>
            <Text
              style={{
                color: colors.risk.high,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "700",
              }}
            >
              {item.severity}
            </Text>
          </View>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {`${formatDateVi(item.period_end_date)} · ${item.taxonomy_version} · Cách ly ${formatDateVi(item.quarantined_at)}`}
          </Text>
        </View>
      ))}
    </View>
  );
}

export function HitlPanelView({
  summary,
  submitting,
  onSubmitFeedback,
}: {
  readonly summary: HitlSummaryResponse | undefined;
  readonly submitting: boolean;
  readonly onSubmitFeedback: (payload: HitlFeedbackRequest) => Promise<boolean>;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [ticker, setTicker] = useState("");
  const [periodEndDate, setPeriodEndDate] = useState("2025-12-31");
  const [signalCode, setSignalCode] = useState("RF_01");
  const [verdict, setVerdict] = useState<HitlFeedbackRequest["verdict"]>("CONFIRMED_RISK");
  const [note, setNote] = useState("");

  const handleSend = async () => {
    const cleanTicker = ticker.trim().toUpperCase();
    if (!cleanTicker || !note.trim()) return;
    const ok = await onSubmitFeedback({
      ticker: cleanTicker,
      period_end_date: periodEndDate.trim() || "2025-12-31",
      signal_code: signalCode.trim() || "RF_01",
      verdict,
      reason_category:
        verdict === "CONFIRMED_RISK"
          ? "CONFIRMED_FUNDAMENTAL_RISK"
          : "SEASONAL_WORKING_CAPITAL",
      note: note.trim(),
    });
    if (ok) {
      setNote("");
    }
  };

  return (
    <View testID="s25-hitl-panel" style={{ gap: spacing[3] }}>
      {summary ? (
        <View style={{ gap: spacing[2] }}>
          <View style={[styles.kpiGrid, { gap: spacing[2] }]}>
            <KpiMetricTile
              label="Tổng phản hồi HITL"
              value={formatIntegerVi(summary.total_feedback)}
              style={styles.kpiHalf}
            />
            <KpiMetricTile
              label="Tỷ lệ ngoại lệ ngành"
              value={formatPercentVi(summary.overall_false_positive_rate, { decimals: 1 })}
              style={styles.kpiHalf}
            />
          </View>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {sanitizeTextVi(
              summary.mrm_governance_note,
              "Phản hồi chuyên gia chỉ phục vụ kiểm định MRM, không làm thay đổi nhãn huấn luyện ML.",
            )}
          </Text>

          {summary.items.slice(0, 8).map((cell, idx) => (
            <View
              key={`${cell.signal_code}-${cell.icb_code_level2}-${idx}`}
              style={[
                styles.subCard,
                {
                  backgroundColor: colors.surface.surface,
                  borderColor: colors.border.default,
                  borderRadius: radius.md,
                  padding: spacing["2_5"],
                },
              ]}
            >
              <Text
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.label.fontSize,
                  fontWeight: "600",
                }}
              >
                {`Ngành ICB ${cell.icb_code_level2} · ${formatIntegerVi(cell.total_count)} lượt`}
              </Text>
              <Text
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                  },
                ]}
              >
                {`Xác nhận rủi ro: ${cell.confirmed_risk_count} · Ngoại lệ: ${cell.benign_exception_count} · FP: ${formatPercentVi(cell.false_positive_rate, { decimals: 1 })}`}
              </Text>
            </View>
          ))}
        </View>
      ) : null}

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
          Ghi nhận phản hồi chuyên gia (SR 11-7)
        </Text>

        <FormField
          testID="s25-hitl-ticker"
          label="Mã cổ phiếu"
          value={ticker}
          onChangeText={setTicker}
          placeholder="DGC"
          autoCapitalize="characters"
        />

        <FormField
          testID="s25-hitl-period"
          label="Ngày kết thúc kỳ (YYYY-MM-DD)"
          value={periodEndDate}
          onChangeText={setPeriodEndDate}
          monospace
        />

        <FormField
          testID="s25-hitl-signal"
          label="Mã quy tắc cảnh báo"
          value={signalCode}
          onChangeText={setSignalCode}
          monospace
        />

        <View style={[styles.rowGap, { gap: spacing[2] }]}>
          {VERDICT_OPTIONS.map((opt) => {
            const active = verdict === opt.value;
            return (
              <Pressable
                key={opt.value}
                testID={`s25-hitl-verdict-${opt.value}`}
                accessibilityRole="button"
                accessibilityLabel={`Chọn kết luận ${opt.label}`}
                accessibilityState={{ selected: active }}
                onPress={() => setVerdict(opt.value)}
                style={[
                  styles.chip,
                  styles.flexOne,
                  {
                    backgroundColor: active
                      ? colors.brand.accentSoft
                      : colors.surface.surfaceMuted,
                    borderColor: active ? colors.brand.accentInk : colors.border.default,
                    borderRadius: radius.md,
                    padding: spacing[2],
                  },
                ]}
              >
                <Text
                  style={{
                    color: active ? colors.brand.accentInk : colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: active ? "700" : "500",
                    textAlign: "center",
                  }}
                >
                  {opt.label}
                </Text>
              </Pressable>
            );
          })}
        </View>

        <FormField
          testID="s25-hitl-note"
          label="Nhận định chuyên môn"
          value={note}
          onChangeText={setNote}
          placeholder="Ghi rõ cơ sở định lượng hoặc thuyết minh BCTC"
        />

        <Button
          testID="s25-hitl-submit-btn"
          title="Gửi phản hồi kiểm định"
          variant="primary"
          loading={submitting}
          disabled={!ticker.trim() || !note.trim()}
          onPress={() => {
            void handleSend();
          }}
        />
      </View>
    </View>
  );
}

export function AuditLogsListView({
  items,
  total,
}: {
  readonly items: readonly AuditLogItemResponse[];
  readonly total: number;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  if (items.length === 0) {
    return (
      <EmptyState
        testID="s25-audit-empty"
        title="Chưa có nhật ký kiểm toán"
        description="Các thao tác phân quyền và phê duyệt QA nội bộ sẽ được ghi nhận tại đây."
      />
    );
  }

  return (
    <View testID="s25-audit-list" style={{ gap: spacing[2] }}>
      <Text
        style={{
          color: colors.ink.muted,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.caption.fontSize,
        }}
      >
        {`Tổng số sự kiện: ${formatIntegerVi(total)}`}
      </Text>
      {items.map((log) => (
        <View
          key={log.audit_id}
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
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "700",
                flex: 1,
              }}
            >
              {log.action}
            </Text>
            <Text
              style={{
                color: log.outcome === "SUCCESS" ? colors.risk.low : colors.risk.high,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "700",
              }}
            >
              {log.outcome}
            </Text>
          </View>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {`${log.actor_role} · ${log.resource_type} · ${formatDateVi(log.created_at)}`}
          </Text>
        </View>
      ))}
    </View>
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
  rowGap: {
    flexDirection: "row",
    alignItems: "center",
  },
  chip: {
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
});
