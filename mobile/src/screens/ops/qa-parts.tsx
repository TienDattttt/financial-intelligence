import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type {
  AuditLogItemResponse,
  AuditQuarantineItem,
  HitlFeedbackRequest,
  HitlReasonCategory,
  HitlSummaryResponse,
  OpsQuarantineTicketItem,
} from "@/api/queries/private-b2b-ops";
import { sanitizeTextVi } from "@/compliance/legal";
import { formatTaxonomyLabelVi } from "@/compliance/ratio-lineage-catalog";
import { Button, EmptyState, FormField, KpiMetricTile } from "@/components";
import { HitlFpRateBarSvg } from "@/components/charts/usage-and-ops-charts-svg";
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

const SCOPE_LABELS_VI: Record<string, string> = { CONSOLIDATED: "Hợp nhất", SEPARATE: "Riêng lẻ" };
const SEVERITY_LABELS_VI: Record<string, string> = {
  CRITICAL: "Nghiêm trọng",
  HIGH: "Cao",
  MEDIUM: "Trung bình",
  LOW: "Thấp",
  WARNING: "Cảnh báo",
  INFO: "Thông tin",
};
const ACTOR_ROLE_LABELS_VI: Record<string, string> = {
  INTERNAL_OPS: "Vận hành nội bộ",
  RESEARCHER: "Nhà nghiên cứu",
  USER: "Nhà đầu tư",
  SYSTEM: "Hệ thống",
};
const OUTCOME_LABELS_VI: Record<string, string> = {
  SUCCESS: "Thành công",
  DENIED: "Bị từ chối",
  FAILURE: "Thất bại",
  FAILED: "Thất bại",
  BLOCKED: "Bị chặn",
  RATE_LIMITED: "Giới hạn tần suất",
};
const RESOURCE_TYPE_LABELS_VI: Record<string, string> = {
  qa_queue: "Hàng đợi QA",
  qa_ticket: "Phiếu QA",
  quarantine: "Cách ly dữ liệu",
  hitl: "Thẩm định chuyên gia",
  issuer_lifecycle: "Vòng đời tổ chức",
  auth: "Tài khoản",
  session: "Phiên đăng nhập",
  workspace: "Không gian làm việc",
  alert_subscription: "Cảnh báo",
  b2b_api_key: "Khóa API",
  b2b_webhook: "Webhook",
  private_credit: "Hồ sơ chưa niêm yết",
};
const OPS_ACTION_LABELS_VI: Record<string, string> = {
  OPS_QA_SYNC: "Đồng bộ hàng đợi QA",
  OPS_QA_ASSIGN: "Nhận xử lý phiếu QA",
  OPS_QA_TICKET_ASSIGN: "Nhận xử lý phiếu QA",
  OPS_QA_REVISION: "Gửi bản chỉnh sửa QA",
  OPS_QA_TICKET_REVISION: "Gửi bản chỉnh sửa QA",
  OPS_QA_DECISION: "Phê duyệt quyết định QA",
  OPS_QA_TICKET_DECISION: "Phê duyệt quyết định QA",
  OPS_ISSUER_SYNC_REQUEST: "Yêu cầu đồng bộ vòng đời tổ chức",
  HITL_FEEDBACK_SUBMITTED: "Gửi phản hồi thẩm định",
  AUTH_LOGIN: "Đăng nhập tài khoản",
  AUTH_MOBILE_LOGIN: "Đăng nhập di động",
  AUTH_LOGOUT: "Đăng xuất tài khoản",
  AUTH_LOGOUT_ALL: "Đăng xuất tất cả thiết bị",
  AUTH_SESSION_REVOKED: "Thu hồi phiên đăng nhập",
  B2B_API_KEY_CREATED: "Tạo khóa API",
  B2B_API_KEY_ROTATED: "Xoay vòng khóa API",
  B2B_API_KEY_REVOKED: "Thu hồi khóa API",
};

const VERDICT_OPTIONS: readonly { readonly value: HitlFeedbackRequest["verdict"]; readonly label: string }[] = [
  { value: "CONFIRMED_RISK", label: "Xác nhận rủi ro" },
  { value: "BENIGN_DOMAIN_EXCEPTION", label: "Ngoại lệ đặc thù ngành" },
];

const HITL_REASON_OPTIONS: readonly { readonly value: HitlReasonCategory; readonly label: string }[] = [
  { value: "CONFIRMED_FUNDAMENTAL_RISK", label: "Xác nhận rủi ro nền tảng" },
  { value: "CONSTRUCTION_PROGRESS_BILLING", label: "Hạch toán tiến độ xây lắp" },
  { value: "HOLDING_ASSOCIATE_DIVIDENDS", label: "Cổ tức công ty liên kết" },
  { value: "SEASONAL_WORKING_CAPITAL", label: "Vốn lưu động mùa vụ" },
  { value: "TRANSIENT_CAPEX_EXPANSION", label: "Đầu tư mở rộng CapEx" },
  { value: "ACCOUNTING_RECLASSIFICATION", label: "Phân loại lại khoản mục" },
  { value: "OTHER", label: "Lý do chuyên môn khác" },
];

const RAW_CODE_RE = /^[A-Z0-9_\s-]+$/;

const formatScopeVi = (raw?: string | null) => (raw ? SCOPE_LABELS_VI[raw.trim().toUpperCase()] ?? "BCTC" : "BCTC");
const formatSeverityVi = (raw?: string | null) => (raw ? SEVERITY_LABELS_VI[raw.trim().toUpperCase()] ?? "Cảnh báo" : "Cảnh báo");
const formatActorRoleVi = (raw?: string | null) => (raw ? ACTOR_ROLE_LABELS_VI[raw.trim().toUpperCase()] ?? "Người dùng" : "Hệ thống");
const formatResourceTypeVi = (raw?: string | null) => (raw ? RESOURCE_TYPE_LABELS_VI[raw.trim().toLowerCase()] ?? "Hệ thống" : "Hệ thống");

function formatOutcomeVi(raw?: string | null): string {
  if (!raw) return "Không xác định";
  const key = raw.trim().toUpperCase();
  return OUTCOME_LABELS_VI[key] ?? (RAW_CODE_RE.test(key) ? "Không xác định" : sanitizeTextVi(raw, "Không xác định"));
}

function formatOpsActionVi(raw?: string | null): string {
  if (!raw) return "Thao tác hệ thống";
  const key = raw.trim().toUpperCase();
  return OPS_ACTION_LABELS_VI[key] ?? (RAW_CODE_RE.test(key) ? "Thao tác vận hành" : sanitizeTextVi(raw, "Thao tác vận hành"));
}

function useOpsStyles() {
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
      captionMuted: {
        color: colors.ink.muted,
        fontFamily: typography.fontFamily.sansPrimary,
        fontSize: typography.scale.caption.fontSize,
      },
      monoCaption: {
        color: colors.ink.subtle,
        fontFamily: typography.fontFamily.monoPrimary,
        fontSize: typography.scale.caption.fontSize,
      },
      cardLg: [
        styles.card,
        { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing[3] },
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
  readonly onSubmitRevision: (ticketId: string, reason: string, sourceUrl: string, rawFileSha256: string) => void;
  readonly onDecision: (ticketId: string, decision: "APPROVE_REINGEST" | "KEEP_QUARANTINED", note: string) => void;
}): React.ReactElement {
  const ui = useOpsStyles();
  const [expanded, setExpanded] = useState(false);
  const [noteInput, setNoteInput] = useState(ticket.root_cause_note || "");
  const [revisionReason, setRevisionReason] = useState("");
  const [revisionUrl, setRevisionUrl] = useState("");
  const [revisionSha, setRevisionSha] = useState("");

  const revisions = ticket.revisions ?? [];
  const statusColor =
    ticket.status === "RESOLVED"
      ? ui.colors.risk.low
      : ticket.status === "IN_REVIEW"
        ? ui.colors.risk.mid
        : ui.colors.risk.high;

  return (
    <View testID={`s25-ticket-${ticket.ticket_id}`} style={[ui.cardLg, { gap: ui.spacing[2] }]}>
      <View style={styles.rowBetween}>
        <View style={styles.flexOne}>
          <Text style={ui.bodyBold}>
            {`${ticket.ticker} · ${formatDateVi(ticket.period_end_date)} (${formatScopeVi(ticket.statement_scope)})`}
          </Text>
          <Text style={ui.captionMuted}>
            {`${formatTaxonomyLabelVi(ticket.taxonomy_version)} · Mức ${formatSeverityVi(ticket.severity)} · Bản sửa #${ticket.latest_revision_no}`}
          </Text>
          <Text selectable style={[TABULAR_NUMS_STYLE, ui.monoCaption, { marginTop: 2 }]}>
            {`Quy tắc: ${ticket.rule_code} · Hồ sơ: ${ticket.filing_id}`}
          </Text>
        </View>
        <Text style={[ui.captionMuted, { color: statusColor, fontWeight: "700" }]}>
          {STATUS_LABELS_VI[ticket.status]}
        </Text>
      </View>

      {ticket.root_cause_note ? (
        <Text style={ui.captionMuted}>{`Ghi chú: ${sanitizeTextVi(ticket.root_cause_note)}`}</Text>
      ) : null}

      {revisions.length > 0 ? (
        <View testID={`s25-revisions-${ticket.ticket_id}`} style={[ui.subCard, { gap: ui.spacing["1_5"] }]}>
          <Text style={[ui.captionMuted, { color: ui.colors.ink.primary, fontWeight: "700" }]}>
            {`Lịch sử bản chỉnh sửa bất biến (${revisions.length})`}
          </Text>
          {revisions.map((rev, idx) => (
            <View
              key={rev.submission_id}
              style={{
                borderTopWidth: idx === 0 ? 0 : StyleSheet.hairlineWidth,
                borderTopColor: ui.colors.border.default,
                paddingTop: idx === 0 ? 0 : ui.spacing[1],
                gap: 2,
              }}
            >
              <View style={styles.rowBetween}>
                <Text style={[TABULAR_NUMS_STYLE, ui.monoCaption, { color: ui.colors.brand.accentInk, fontWeight: "700" }]}>
                  {`Bản #${rev.revision_no} · ${rev.reingest_status}`}
                </Text>
                <Text style={[TABULAR_NUMS_STYLE, ui.monoCaption]}>{formatDateVi(rev.submitted_at)}</Text>
              </View>
              <Text style={[ui.captionMuted, { color: ui.colors.ink.primary }]}>{sanitizeTextVi(rev.reason)}</Text>
              {rev.raw_file_sha256 ? (
                <Text selectable style={ui.monoCaption}>{`SHA-256: ${rev.raw_file_sha256.slice(0, 16)}…`}</Text>
              ) : null}
            </View>
          ))}
        </View>
      ) : null}

      <View style={[styles.rowGap, { gap: ui.spacing[2] }]}>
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
        <View style={[ui.subCard, { padding: ui.spacing[3], gap: ui.spacing[2] }]}>
          <FormField
            testID={`s25-note-${ticket.ticket_id}`}
            label="Ghi chú nguyên nhân / quyết định"
            value={noteInput}
            onChangeText={setNoteInput}
            placeholder="Nhập mô tả chênh lệch hoặc kết luận rà soát"
          />
          <FormField
            testID={`s25-revision-reason-${ticket.ticket_id}`}
            label="Lý do gửi bản chỉnh sửa (tùy chọn)"
            value={revisionReason}
            onChangeText={setRevisionReason}
            placeholder="Bổ sung phụ lục kiểm toán"
          />
          <FormField
            testID={`s25-revision-url-${ticket.ticket_id}`}
            label="URL nguồn đối chiếu (tùy chọn)"
            value={revisionUrl}
            onChangeText={setRevisionUrl}
            placeholder="https://..."
            autoCapitalize="none"
          />
          <FormField
            testID={`s25-revision-sha256-${ticket.ticket_id}`}
            label="Mã băm tệp gốc SHA-256 (tùy chọn)"
            value={revisionSha}
            onChangeText={setRevisionSha}
            placeholder="64 ký tự hex kiểm chứng toàn vẹn"
            autoCapitalize="none"
            monospace
          />
          <Button
            testID={`s25-submit-revision-${ticket.ticket_id}`}
            title="Gửi bản chỉnh sửa"
            variant="secondary"
            size="sm"
            disabled={busy || !revisionReason.trim()}
            onPress={() => onSubmitRevision(ticket.ticket_id, revisionReason.trim(), revisionUrl.trim(), revisionSha.trim())}
          />
          <View style={[styles.rowGap, { gap: ui.spacing[2] }]}>
            <Button
              testID={`s25-approve-${ticket.ticket_id}`}
              title="Duyệt tái nạp"
              variant="primary"
              size="sm"
              disabled={busy}
              onPress={() => onDecision(ticket.ticket_id, "APPROVE_REINGEST", noteInput.trim() || "Đã xác minh số liệu hợp lệ")}
              style={styles.flexOne}
            />
            <Button
              testID={`s25-keep-quarantined-${ticket.ticket_id}`}
              title="Giữ cách ly"
              variant="destructive"
              size="sm"
              disabled={busy}
              onPress={() => onDecision(ticket.ticket_id, "KEEP_QUARANTINED", noteInput.trim() || "Giữ cách ly do thiếu cân đối")}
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
  const ui = useOpsStyles();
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
    <View testID="s25-quarantine-list" style={{ gap: ui.spacing[2] }}>
      <Text style={ui.captionMuted}>{`Tổng số bản ghi cách ly: ${formatIntegerVi(total)}`}</Text>
      {items.map((item, idx) => (
        <View key={`${item.filing_id}-${item.rule_code}-${idx}`} style={[ui.cardMd, { gap: 4 }]}>
          <View style={styles.rowBetween}>
            <Text style={ui.labelBold}>{`${item.filing_id} · ${formatScopeVi(item.statement_scope)}`}</Text>
            <Text style={[ui.captionMuted, { color: ui.colors.risk.high, fontWeight: "700" }]}>
              {formatSeverityVi(item.severity)}
            </Text>
          </View>
          <Text style={ui.captionMuted}>
            {`${formatDateVi(item.period_end_date)} · ${formatTaxonomyLabelVi(item.taxonomy_version)} · Cách ly ${formatDateVi(item.quarantined_at)}`}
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
  const ui = useOpsStyles();
  const [ticker, setTicker] = useState("");
  const [periodEndDate, setPeriodEndDate] = useState("2025-12-31");
  const [signalCode, setSignalCode] = useState("RF_01");
  const [verdict, setVerdict] = useState<HitlFeedbackRequest["verdict"]>("CONFIRMED_RISK");
  const [reasonCategory, setReasonCategory] = useState<HitlReasonCategory>("CONFIRMED_FUNDAMENTAL_RISK");
  const [citationPage, setCitationPage] = useState("");
  const [note, setNote] = useState("");

  const handleSelectVerdict = (next: HitlFeedbackRequest["verdict"]) => {
    setVerdict(next);
    if (next === "CONFIRMED_RISK") setReasonCategory("CONFIRMED_FUNDAMENTAL_RISK");
    else if (reasonCategory === "CONFIRMED_FUNDAMENTAL_RISK") setReasonCategory("SEASONAL_WORKING_CAPITAL");
  };

  const handleSend = async () => {
    const cleanTicker = ticker.trim().toUpperCase();
    if (!cleanTicker || !note.trim()) return;
    const parsedPage = Number.parseInt(citationPage.trim(), 10);
    const ok = await onSubmitFeedback({
      ticker: cleanTicker,
      period_end_date: periodEndDate.trim() || "2025-12-31",
      signal_code: signalCode.trim() || "RF_01",
      verdict,
      reason_category: reasonCategory,
      citation_page: Number.isFinite(parsedPage) && parsedPage > 0 ? parsedPage : null,
      note: note.trim(),
    });
    if (ok) {
      setNote("");
      setCitationPage("");
    }
  };

  return (
    <View testID="s25-hitl-panel" style={{ gap: ui.spacing[3] }}>
      {summary ? (
        <View style={{ gap: ui.spacing[2] }}>
          <View style={[styles.kpiGrid, { gap: ui.spacing[2] }]}>
            <KpiMetricTile label="Tổng phản hồi HITL" value={formatIntegerVi(summary.total_feedback)} style={styles.kpiHalf} />
            <KpiMetricTile
              label="Tỷ lệ ngoại lệ ngành"
              value={formatPercentVi(summary.overall_false_positive_rate, { decimals: 1 })}
              style={styles.kpiHalf}
            />
          </View>

          <View style={ui.cardLg}>
            <HitlFpRateBarSvg items={summary.items} overallRate={summary.overall_false_positive_rate} />
          </View>

          <Text style={ui.captionMuted}>
            {sanitizeTextVi(
              summary.mrm_governance_note,
              "Phản hồi chuyên gia chỉ phục vụ kiểm định MRM, không làm thay đổi nhãn huấn luyện ML.",
            )}
          </Text>

          {summary.items.slice(0, 8).map((cell, idx) => (
            <View
              key={`${cell.signal_code}-${cell.icb_code_level2}-${idx}`}
              style={[ui.cardMd, { padding: ui.spacing["2_5"] }]}
            >
              <Text style={[ui.labelBold, { fontWeight: "600" }]}>
                {`Ngành ICB ${cell.icb_code_level2} · ${formatIntegerVi(cell.total_count)} lượt`}
              </Text>
              <Text style={[TABULAR_NUMS_STYLE, ui.monoCaption, { color: ui.colors.ink.muted }]}>
                {`Xác nhận rủi ro: ${cell.confirmed_risk_count} · Ngoại lệ: ${cell.benign_exception_count} · FP: ${formatPercentVi(cell.false_positive_rate, { decimals: 1 })}`}
              </Text>
            </View>
          ))}
        </View>
      ) : null}

      <View style={[ui.cardLg, { padding: ui.spacing[4], gap: ui.spacing[2] }]}>
        <Text style={ui.sectionTitle}>Ghi nhận phản hồi chuyên gia (SR 11-7)</Text>
        <FormField testID="s25-hitl-ticker" label="Mã cổ phiếu" value={ticker} onChangeText={setTicker} placeholder="DGC" autoCapitalize="characters" />
        <FormField testID="s25-hitl-period" label="Ngày kết thúc kỳ (YYYY-MM-DD)" value={periodEndDate} onChangeText={setPeriodEndDate} monospace />
        <FormField testID="s25-hitl-signal" label="Mã quy tắc cảnh báo" value={signalCode} onChangeText={setSignalCode} monospace />

        <View style={[styles.rowGap, { gap: ui.spacing[2] }]}>
          {VERDICT_OPTIONS.map((opt) => {
            const active = verdict === opt.value;
            return (
              <Pressable
                key={opt.value}
                testID={`s25-hitl-verdict-${opt.value}`}
                accessibilityRole="button"
                accessibilityLabel={`Chọn kết luận ${opt.label}`}
                accessibilityState={{ selected: active }}
                onPress={() => handleSelectVerdict(opt.value)}
                style={[
                  styles.chip,
                  styles.flexOne,
                  {
                    backgroundColor: active ? ui.colors.brand.accentSoft : ui.colors.surface.surfaceMuted,
                    borderColor: active ? ui.colors.brand.accentInk : ui.colors.border.default,
                    borderRadius: ui.radius.md,
                    padding: ui.spacing[2],
                  },
                ]}
              >
                <Text style={[ui.captionMuted, { color: active ? ui.colors.brand.accentInk : ui.colors.ink.primary, fontWeight: active ? "700" : "500", textAlign: "center" }]}>
                  {opt.label}
                </Text>
              </Pressable>
            );
          })}
        </View>

        <Text style={[ui.labelBold, { fontWeight: "600" }]}>Nhóm nguyên nhân thẩm định (7 phân loại)</Text>
        <View style={[styles.chipRow, { gap: ui.spacing["1_5"] }]}>
          {HITL_REASON_OPTIONS.map((opt) => {
            const active = reasonCategory === opt.value;
            return (
              <Pressable
                key={opt.value}
                testID={`s25-hitl-reason-${opt.value}`}
                accessibilityRole="button"
                accessibilityLabel={`Chọn lý do ${opt.label}`}
                accessibilityState={{ selected: active }}
                onPress={() => setReasonCategory(opt.value)}
                style={[
                  styles.chip,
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
                  {opt.label}
                </Text>
              </Pressable>
            );
          })}
        </View>

        <FormField
          testID="s25-hitl-citation-page"
          label="Trang trích dẫn thuyết minh BCTC (tùy chọn)"
          value={citationPage}
          onChangeText={setCitationPage}
          placeholder="VD: 24"
          keyboardType="number-pad"
          monospace
        />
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
  const ui = useOpsStyles();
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
    <View testID="s25-audit-list" style={{ gap: ui.spacing[2] }}>
      <Text style={ui.captionMuted}>{`Tổng số sự kiện: ${formatIntegerVi(total)}`}</Text>
      {items.map((log) => (
        <View key={log.audit_id} style={[ui.cardMd, { gap: 4 }]}>
          <View style={styles.rowBetween}>
            <Text style={[ui.labelBold, styles.flexOne]}>{formatOpsActionVi(log.action)}</Text>
            <Text
              style={[
                ui.captionMuted,
                { color: log.outcome.toUpperCase() === "SUCCESS" ? ui.colors.risk.low : ui.colors.risk.high, fontWeight: "700" },
              ]}
            >
              {formatOutcomeVi(log.outcome)}
            </Text>
          </View>
          <Text style={ui.captionMuted}>
            {`${formatActorRoleVi(log.actor_role)} · ${formatResourceTypeVi(log.resource_type)} · ${formatDateVi(log.created_at)}`}
          </Text>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  rowBetween: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  rowGap: { flexDirection: "row", alignItems: "center" },
  chipRow: { flexDirection: "row", flexWrap: "wrap" },
  chip: { borderWidth: 1, borderCurve: "continuous", alignItems: "center", justifyContent: "center" },
  kpiGrid: { flexDirection: "row", flexWrap: "wrap" },
  kpiHalf: { flexGrow: 1, minWidth: "46%" },
});
