import React, { useCallback, useContext, useState } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { ApiError } from "@/api/client";
import { useMetaPeriodsQuery } from "@/api/queries/meta-and-issuers";
import {
  type HitlFeedbackRequest,
  type OpsIssuerLifecycleResponse,
  type OpsIssuerSyncRequest,
  type OpsQaTicketStatusFilter,
  useCreateIssuerSyncRequestMutation,
  useHitlSummaryQuery,
  useOpsAssignTicketMutation,
  useOpsAuditLogsQuery,
  useOpsDecideTicketMutation,
  useOpsIssuerLifecycleQuery,
  useOpsQaQueueQuery,
  useOpsQaSyncMutation,
  useOpsQuarantineQuery,
  useOpsSubmitRevisionMutation,
  useSubmitHitlFeedbackMutation,
} from "@/api/queries/private-b2b-ops";
import { sanitizeClientError } from "@/api/sanitizer";
import { resolveLatestFiscalQuarterEndDate } from "@/compliance/audit-labels";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  Button,
  ContinuityTopBar,
  DestructiveConfirmDialog,
  EmptyState,
  ErrorRetry,
  FormField,
  LegalFooter,
  PermissionGate,
  ScrollablePillTabs,
  SkeletonShimmer,
  useToast,
  type TabOption,
} from "@/components";
import { useGlobalContext } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatDateVi, formatIntegerVi } from "@/utils/format-vn";
import {
  AuditLogsListView,
  HitlPanelView,
  QaTicketCard,
  QuarantineListView,
} from "./qa-parts";
import { EscalationsTab } from "./escalations-tab";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

function formatErrorVi(err: unknown): string {
  return err instanceof ApiError
    ? err.message
    : sanitizeClientError(err instanceof Error ? err.message : "", 0);
}

type OpsTab = "queue" | "quarantine" | "hitl" | "audit" | "lifecycle" | "escalations";
type LifecycleEventType = OpsIssuerSyncRequest["event_type"];
type LifecycleExchange = OpsIssuerSyncRequest["exchange"];

const OPS_TABS: readonly TabOption<OpsTab>[] = [
  { key: "queue", label: "Hàng đợi QA", testID: "s25-tab-queue" },
  { key: "quarantine", label: "Cách ly", testID: "s25-tab-quarantine" },
  { key: "hitl", label: "HITL", testID: "s25-tab-hitl" },
  { key: "audit", label: "Nhật ký", testID: "s25-tab-audit" },
  { key: "lifecycle", label: "Vòng đời", testID: "s25-tab-lifecycle" },
  { key: "escalations", label: "Chuyển cấp AI", testID: "s25-tab-escalations" },
];

const STATUS_FILTERS: readonly {
  readonly value: OpsQaTicketStatusFilter;
  readonly label: string;
}[] = [
  { value: null, label: "Tất cả" },
  { value: "OPEN", label: "Mới mở" },
  { value: "IN_REVIEW", label: "Đang xử lý" },
  { value: "RESOLVED", label: "Đã xử lý" },
];

const LIFECYCLE_EXCHANGES: readonly { readonly value: string | null; readonly label: string }[] = [
  { value: null, label: "Tất cả" },
  { value: "HOSE", label: "HOSE" },
  { value: "HNX", label: "HNX" },
  { value: "UPCOM", label: "UPCOM" },
  { value: "DELISTED", label: "Đã hủy NY" },
];

const SYNC_EVENT_TYPES: readonly {
  readonly value: LifecycleEventType;
  readonly label: string;
}[] = [
  { value: "IPO_LISTING", label: "Niêm yết mới (IPO)" },
  { value: "EXCHANGE_TRANSFER", label: "Chuyển sàn GDCK" },
  { value: "DELISTING", label: "Hủy niêm yết" },
  { value: "FY_END_CHANGE", label: "Đổi năm tài chính" },
  { value: "METADATA_SYNC", label: "Đồng bộ thông tin" },
];

const SYNC_EXCHANGES: readonly LifecycleExchange[] = ["HOSE", "HNX", "UPCOM", "DELISTED"];

const EVENT_TYPE_LABEL_MAP: Record<LifecycleEventType, string> = {
  IPO_LISTING: "Niêm yết mới (IPO)",
  EXCHANGE_TRANSFER: "Chuyển sàn GDCK",
  DELISTING: "Hủy niêm yết",
  FY_END_CHANGE: "Đổi năm tài chính",
  METADATA_SYNC: "Đồng bộ thông tin",
};

function IssuerLifecycleTabView({
  data,
  exchangeFilter,
  searchQuery,
  submitting,
  onExchangeChange,
  onSearchChange,
  onSubmitSync,
}: {
  readonly data: OpsIssuerLifecycleResponse | undefined;
  readonly exchangeFilter: string | null;
  readonly searchQuery: string;
  readonly submitting: boolean;
  readonly onExchangeChange: (next: string | null) => void;
  readonly onSearchChange: (next: string) => void;
  readonly onSubmitSync: (payload: OpsIssuerSyncRequest) => Promise<boolean>;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [ticker, setTicker] = useState("");
  const [exchange, setExchange] = useState<LifecycleExchange>("HOSE");
  const [eventType, setEventType] = useState<LifecycleEventType>("IPO_LISTING");
  const [defaultEffectiveDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [effectiveDate, setEffectiveDate] = useState(defaultEffectiveDate);
  const [fyEndMonth, setFyEndMonth] = useState("12");
  const [previousExchange, setPreviousExchange] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [notes, setNotes] = useState("");

  const handleSubmit = async () => {
    const cleanTicker = ticker.trim().toUpperCase();
    if (!cleanTicker) return;
    const parsedMonth = Number.parseInt(fyEndMonth.trim(), 10);
    const ok = await onSubmitSync({
      ticker: cleanTicker,
      exchange,
      event_type: eventType,
      effective_date: effectiveDate.trim() || defaultEffectiveDate,
      fy_end_month:
        Number.isFinite(parsedMonth) && parsedMonth >= 1 && parsedMonth <= 12
          ? parsedMonth
          : 12,
      previous_exchange: previousExchange.trim().toUpperCase() || null,
      source_url: sourceUrl.trim(),
      notes: notes.trim(),
    });
    if (ok) {
      setTicker("");
      setPreviousExchange("");
      setSourceUrl("");
      setNotes("");
    }
  };

  const items = data?.items ?? [];

  return (
    <View testID="s25-lifecycle-panel" style={{ gap: spacing[3] }}>
      <View
        testID="s25-lifecycle-sync-form"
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
          Tạo sự kiện vòng đời tổ chức niêm yết
        </Text>

        <View style={[styles.chipRow, { gap: spacing["1_5"] }]}>
          {SYNC_EVENT_TYPES.map((opt) => {
            const active = eventType === opt.value;
            return (
              <Pressable
                key={opt.value}
                testID={`s25-lifecycle-event-${opt.value}`}
                accessibilityRole="button"
                accessibilityLabel={`Chọn sự kiện ${opt.label}`}
                accessibilityState={{ selected: active }}
                onPress={() => setEventType(opt.value)}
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
                  {opt.label}
                </Text>
              </Pressable>
            );
          })}
        </View>

        <FormField
          testID="s25-lifecycle-ticker"
          label="Mã cổ phiếu"
          value={ticker}
          onChangeText={setTicker}
          placeholder="VD: VNM, FPT"
          autoCapitalize="characters"
          monospace
        />

        <View style={[styles.chipRow, { gap: spacing["1_5"] }]}>
          {SYNC_EXCHANGES.map((ex) => {
            const active = exchange === ex;
            return (
              <Pressable
                key={ex}
                testID={`s25-lifecycle-ex-${ex}`}
                accessibilityRole="button"
                accessibilityLabel={`Chọn sàn ${ex}`}
                accessibilityState={{ selected: active }}
                onPress={() => setExchange(ex)}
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
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: active ? "700" : "500",
                  }}
                >
                  {ex}
                </Text>
              </Pressable>
            );
          })}
        </View>

        <FormField
          testID="s25-lifecycle-effective-date"
          label="Ngày hiệu lực (YYYY-MM-DD)"
          value={effectiveDate}
          onChangeText={setEffectiveDate}
          monospace
        />

        <FormField
          testID="s25-lifecycle-fy-month"
          label="Tháng kết thúc năm tài chính (1–12)"
          value={fyEndMonth}
          onChangeText={setFyEndMonth}
          keyboardType="number-pad"
          monospace
        />

        {eventType === "EXCHANGE_TRANSFER" ? (
          <FormField
            testID="s25-lifecycle-prev-exchange"
            label="Sàn giao dịch trước chuyển sàn (tùy chọn)"
            value={previousExchange}
            onChangeText={setPreviousExchange}
            placeholder="HNX hoặc UPCOM"
            autoCapitalize="characters"
            monospace
          />
        ) : null}

        <FormField
          testID="s25-lifecycle-source-url"
          label="URL quyết định công bố (tùy chọn)"
          value={sourceUrl}
          onChangeText={setSourceUrl}
          placeholder="https://..."
          autoCapitalize="none"
        />

        <FormField
          testID="s25-lifecycle-notes"
          label="Ghi chú vận hành"
          value={notes}
          onChangeText={setNotes}
          placeholder="Ghi rõ căn cứ quyết định Sở GDCK hoặc ĐHĐCĐ"
        />

        <Button
          testID="s25-lifecycle-submit-btn"
          title="Gửi yêu cầu đồng bộ vòng đời"
          variant="primary"
          size="sm"
          loading={submitting}
          disabled={!ticker.trim()}
          onPress={() => {
            void handleSubmit();
          }}
        />
      </View>

      <FormField
        testID="s25-lifecycle-search"
        label="Tìm kiếm mã tổ chức niêm yết"
        value={searchQuery}
        onChangeText={onSearchChange}
        placeholder="Nhập mã cổ phiếu hoặc tên doanh nghiệp..."
      />

      <View style={[styles.chipRow, { gap: spacing["1_5"] }]}>
        {LIFECYCLE_EXCHANGES.map((opt) => {
          const active = exchangeFilter === opt.value;
          return (
            <Pressable
              key={opt.value ?? "ALL"}
              testID={`s25-lifecycle-filter-${opt.value ?? "ALL"}`}
              accessibilityRole="button"
              accessibilityLabel={`Lọc sàn ${opt.label}`}
              accessibilityState={{ selected: active }}
              onPress={() => onExchangeChange(opt.value)}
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
                {opt.label}
              </Text>
            </Pressable>
          );
        })}
      </View>

      <Text
        style={{
          color: colors.ink.muted,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.caption.fontSize,
        }}
      >
        {`Tổng số tổ chức theo dõi: ${formatIntegerVi(data?.total ?? items.length)}`}
      </Text>

      {items.length === 0 ? (
        <EmptyState
          testID="s25-lifecycle-empty"
          title="Không có tổ chức niêm yết phù hợp"
          description="Thử xóa bộ lọc sàn hoặc nhập mã cổ phiếu khác."
        />
      ) : (
        <View style={{ gap: spacing[2] }}>
          {items.map((item) => (
            <View
              key={item.issuer_id}
              testID={`s25-lifecycle-item-${item.ticker}`}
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
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.label.fontSize,
                      fontWeight: "700",
                      flex: 1,
                    },
                  ]}
                >
                  {`${item.ticker}${item.company_name_vn ? ` · ${sanitizeTextVi(item.company_name_vn)}` : ""}`}
                </Text>
                <Text
                  style={{
                    color: item.delisted_date ? colors.risk.high : colors.brand.accentInk,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "700",
                  }}
                >
                  {item.exchange}
                </Text>
              </View>
              <Text
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                }}
              >
                {`Kết thúc NĐTC: tháng ${item.fy_end_month}${item.delisted_date ? ` · Hủy niêm yết ${formatDateVi(item.delisted_date)}` : ""}`}
              </Text>
              {(item.recent_events ?? []).slice(0, 3).map((ev) => (
                <Text
                  key={ev.event_id}
                  style={{
                    color: colors.ink.subtle,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                  }}
                >
                  {`• ${EVENT_TYPE_LABEL_MAP[ev.event_type] ?? ev.event_type} (${formatDateVi(ev.effective_date)}) · ${ev.status}`}
                </Text>
              ))}
            </View>
          ))}
        </View>
      )}
    </View>
  );
}

function OpsQaContent(): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();

  const [activeTab, setActiveTab] = useState<OpsTab>("queue");
  const [statusFilter, setStatusFilter] = useState<OpsQaTicketStatusFilter>(null);
  const [lifecycleExchange, setLifecycleExchange] = useState<string | null>(null);
  const [lifecycleSearch, setLifecycleSearch] = useState("");
  const [pendingDecision, setPendingDecision] = useState<{
    readonly ticketId: string;
    readonly ticker: string;
    readonly decision: "APPROVE_REINGEST" | "KEEP_QUARANTINED";
    readonly note: string;
  } | null>(null);

  const qaQueueQuery = useOpsQaQueueQuery(statusFilter, {
    enabled: activeTab === "queue",
  });
  const quarantineQuery = useOpsQuarantineQuery(25, 0, {
    enabled: activeTab === "quarantine",
  });
  const hitlSummaryQuery = useHitlSummaryQuery({
    enabled: activeTab === "hitl",
  });
  const globalCtx = useGlobalContext();
  const metaPeriodsQuery = useMetaPeriodsQuery({
    enabled: activeTab === "hitl" && !globalCtx.periodEndDate,
  });
  const defaultHitlPeriodEndDate =
    globalCtx.periodEndDate ??
    metaPeriodsQuery.data?.freshness?.bctc_latest_period_end_date ??
    metaPeriodsQuery.data?.available_periods?.CONSOLIDATED?.QUARTER?.[0] ??
    metaPeriodsQuery.data?.available_periods?.CONSOLIDATED?.ANNUAL?.[0] ??
    resolveLatestFiscalQuarterEndDate();
  const auditLogsQuery = useOpsAuditLogsQuery(25, 0, null, {
    enabled: activeTab === "audit",
  });
  const lifecycleQuery = useOpsIssuerLifecycleQuery(
    { exchange: lifecycleExchange, q: lifecycleSearch, limit: 30, offset: 0 },
    { enabled: activeTab === "lifecycle" },
  );

  const syncMutation = useOpsQaSyncMutation();
  const assignMutation = useOpsAssignTicketMutation();
  const revisionMutation = useOpsSubmitRevisionMutation();
  const decisionMutation = useOpsDecideTicketMutation();
  const hitlMutation = useSubmitHitlFeedbackMutation();
  const lifecycleSyncMutation = useCreateIssuerSyncRequestMutation();

  const isMutatingTicket =
    assignMutation.isPending ||
    revisionMutation.isPending ||
    decisionMutation.isPending;

  const handleSyncQueue = useCallback(async () => {
    try {
      const res = await syncMutation.mutateAsync();
      showToast(`Đã đồng bộ ${res.synced_count} phiếu kiểm định.`, "success");
    } catch (err) {
      showToast(formatErrorVi(err), "error");
    }
  }, [showToast, syncMutation]);

  const handleAssignSelf = useCallback(
    async (ticketId: string, note: string) => {
      try {
        await assignMutation.mutateAsync({
          ticketId,
          payload: { root_cause_note: note },
        });
        showToast("Đã nhận xử lý phiếu kiểm định.", "success");
      } catch (err) {
        showToast(formatErrorVi(err), "error");
      }
    },
    [assignMutation, showToast],
  );

  const handleSubmitRevision = useCallback(
    async (ticketId: string, reason: string, sourceUrl: string, rawFileSha256: string) => {
      try {
        await revisionMutation.mutateAsync({
          ticketId,
          payload: {
            reason,
            source_url: sourceUrl || null,
            raw_file_sha256: rawFileSha256 || null,
          },
        });
        showToast("Đã gửi bản chỉnh sửa và kích hoạt rà soát.", "success");
      } catch (err) {
        showToast(formatErrorVi(err), "error");
      }
    },
    [revisionMutation, showToast],
  );

  const handleConfirmDecision = useCallback(async () => {
    if (!pendingDecision) return;
    const { ticketId, decision, note } = pendingDecision;
    try {
      await decisionMutation.mutateAsync({
        ticketId,
        payload: { decision, note },
      });
      setPendingDecision(null);
      showToast(
        decision === "APPROVE_REINGEST"
          ? "Đã phê duyệt tái nạp dữ liệu."
          : "Đã xác nhận giữ cách ly.",
        "success",
      );
    } catch (err) {
      showToast(formatErrorVi(err), "error");
    }
  }, [decisionMutation, pendingDecision, showToast]);

  const handleSubmitHitl = useCallback(
    async (payload: HitlFeedbackRequest): Promise<boolean> => {
      try {
        await hitlMutation.mutateAsync(payload);
        showToast("Đã lưu phản hồi thẩm định chuyên gia.", "success");
        return true;
      } catch (err) {
        showToast(formatErrorVi(err), "error");
        return false;
      }
    },
    [hitlMutation, showToast],
  );

  const handleSubmitLifecycleSync = useCallback(
    async (payload: OpsIssuerSyncRequest): Promise<boolean> => {
      try {
        await lifecycleSyncMutation.mutateAsync(payload);
        showToast(`Đã ghi nhận yêu cầu đồng bộ vòng đời cho ${payload.ticker}.`, "success");
        return true;
      } catch (err) {
        showToast(formatErrorVi(err), "error");
        return false;
      }
    },
    [lifecycleSyncMutation, showToast],
  );

  return (
    <View style={{ gap: spacing[3] }}>
      <ScrollablePillTabs
        testID="s25-ops-tabs"
        options={OPS_TABS}
        value={activeTab}
        onChange={setActiveTab}
      />

      {activeTab === "queue" ? (
        <View testID="s25-queue-panel" style={{ gap: spacing[3] }}>
          <View style={[styles.rowBetween, { gap: spacing[2] }]}>
            <Button
              testID="s25-sync-queue-btn"
              title="Đồng bộ phiếu từ kiểm định"
              variant="secondary"
              size="sm"
              loading={syncMutation.isPending}
              onPress={() => {
                void handleSyncQueue();
              }}
              style={styles.flexOne}
            />
          </View>

          <View style={[styles.chipRow, { gap: spacing["1_5"] }]}>
            {STATUS_FILTERS.map((f) => {
              const active = statusFilter === f.value;
              return (
                <Pressable
                  key={f.value ?? "ALL"}
                  testID={`s25-status-${f.value ?? "ALL"}`}
                  accessibilityRole="button"
                  accessibilityLabel={`Lọc trạng thái ${f.label}`}
                  accessibilityState={{ selected: active }}
                  onPress={() => setStatusFilter(f.value)}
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
                    {f.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>

          {qaQueueQuery.isLoading ? (
            <SkeletonShimmer height={120} />
          ) : qaQueueQuery.isError ? (
            <ErrorRetry
              message={formatErrorVi(qaQueueQuery.error)}
              onRetry={() => {
                void qaQueueQuery.refetch();
              }}
            />
          ) : !qaQueueQuery.data || qaQueueQuery.data.items.length === 0 ? (
            <EmptyState
              testID="s25-queue-empty"
              title="Hàng đợi QA đang trống"
              description="Nhấn Đồng bộ để kiểm tra các phiếu phát sinh từ kiểm định dữ liệu."
            />
          ) : (
            qaQueueQuery.data.items.map((ticket) => (
              <QaTicketCard
                key={ticket.ticket_id}
                ticket={ticket}
                busy={isMutatingTicket}
                onAssignSelf={(id, note) => {
                  void handleAssignSelf(id, note);
                }}
                onSubmitRevision={(id, reason, url, sha) => {
                  void handleSubmitRevision(id, reason, url, sha);
                }}
                onDecision={(id, decision, note) => {
                  setPendingDecision({
                    ticketId: id,
                    ticker: ticket.ticker,
                    decision,
                    note,
                  });
                }}
              />
            ))
          )}
        </View>
      ) : null}

      {activeTab === "quarantine" ? (
        quarantineQuery.isLoading ? (
          <SkeletonShimmer height={120} />
        ) : quarantineQuery.isError ? (
          <ErrorRetry
            message={formatErrorVi(quarantineQuery.error)}
            onRetry={() => {
              void quarantineQuery.refetch();
            }}
          />
        ) : (
          <QuarantineListView
            items={quarantineQuery.data?.items ?? []}
            total={quarantineQuery.data?.total ?? 0}
          />
        )
      ) : null}

      {activeTab === "hitl" ? (
        hitlSummaryQuery.isLoading ? (
          <SkeletonShimmer height={120} />
        ) : hitlSummaryQuery.isError ? (
          <ErrorRetry
            message={formatErrorVi(hitlSummaryQuery.error)}
            onRetry={() => {
              void hitlSummaryQuery.refetch();
            }}
          />
        ) : (
          <HitlPanelView
            summary={hitlSummaryQuery.data}
            submitting={hitlMutation.isPending}
            defaultPeriodEndDate={defaultHitlPeriodEndDate}
            onSubmitFeedback={handleSubmitHitl}
          />
        )
      ) : null}

      {activeTab === "audit" ? (
        auditLogsQuery.isLoading ? (
          <SkeletonShimmer height={120} />
        ) : auditLogsQuery.isError ? (
          <ErrorRetry
            message={formatErrorVi(auditLogsQuery.error)}
            onRetry={() => {
              void auditLogsQuery.refetch();
            }}
          />
        ) : (
          <AuditLogsListView
            items={auditLogsQuery.data?.items ?? []}
            total={auditLogsQuery.data?.total ?? 0}
          />
        )
      ) : null}

      {activeTab === "lifecycle" ? (
        lifecycleQuery.isLoading && !lifecycleQuery.data ? (
          <SkeletonShimmer height={120} />
        ) : lifecycleQuery.isError ? (
          <ErrorRetry
            message={formatErrorVi(lifecycleQuery.error)}
            onRetry={() => {
              void lifecycleQuery.refetch();
            }}
          />
        ) : (
          <IssuerLifecycleTabView
            data={lifecycleQuery.data}
            exchangeFilter={lifecycleExchange}
            searchQuery={lifecycleSearch}
            submitting={lifecycleSyncMutation.isPending}
            onExchangeChange={setLifecycleExchange}
            onSearchChange={setLifecycleSearch}
            onSubmitSync={handleSubmitLifecycleSync}
          />
        )
      ) : null}

      {activeTab === "escalations" ? (
        <EscalationsTab enabled={activeTab === "escalations"} />
      ) : null}

      <DestructiveConfirmDialog
        testID="s25-decision-dialog"
        visible={pendingDecision !== null}
        title={
          pendingDecision?.decision === "APPROVE_REINGEST"
            ? "Phê duyệt tái nạp dữ liệu?"
            : "Xác nhận giữ cách ly hồ sơ?"
        }
        description={
          pendingDecision?.decision === "APPROVE_REINGEST"
            ? `Hồ sơ ${pendingDecision.ticker} sẽ được đưa vào quy trình tái nạp dữ liệu chính thức và ghi nhận vào nhật ký kiểm toán.`
            : `Hồ sơ ${pendingDecision?.ticker ?? ""} sẽ tiếp tục bị cách ly khỏi dữ liệu phân tích công khai.`
        }
        confirmLabel={
          pendingDecision?.decision === "APPROVE_REINGEST"
            ? "Duyệt tái nạp"
            : "Giữ cách ly"
        }
        loading={decisionMutation.isPending}
        onCancel={() => {
          if (!decisionMutation.isPending) {
            setPendingDecision(null);
          }
        }}
        onConfirm={() => {
          void handleConfirmDecision();
        }}
      />
    </View>
  );
}

export function OpsQaScreen(): React.ReactElement {
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, spacing } = useTheme();
  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  return (
    <View testID="s25-ops-qa-screen" style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar
        variant="push"
        title="Hàng đợi Kiểm soát Chất lượng"
        subtitle="Vận hành nội bộ · Cách ly, QA, HITL & Vòng đời"
      />

      <KeyboardAvoidingView
        style={styles.flexOne}
        behavior={
          Platform.OS === "ios"
            ? "padding"
            : Platform.OS === "android"
              ? "height"
              : undefined
        }
      >
        <ScrollView
          style={styles.flexOne}
          contentInsetAdjustmentBehavior="automatic"
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{
            paddingHorizontal: gutter,
            paddingTop: spacing[3],
            paddingBottom: spacing[8] + insets.bottom,
            gap: spacing[3],
          }}
        >
          <PermissionGate allowedRoles={["INTERNAL_OPS"]}>
            <OpsQaContent />
          </PermissionGate>

          <LegalFooter showLaws />
        </ScrollView>
      </KeyboardAvoidingView>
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
});
