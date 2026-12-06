import React, { useCallback, useState } from "react";
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";

import {
  type HitlFeedbackRequest,
  type OpsQaTicketStatusFilter,
  useHitlSummaryQuery,
  useOpsAssignTicketMutation,
  useOpsAuditLogsQuery,
  useOpsDecideTicketMutation,
  useOpsQaQueueQuery,
  useOpsQaSyncMutation,
  useOpsQuarantineQuery,
  useOpsSubmitRevisionMutation,
  useSubmitHitlFeedbackMutation,
} from "@/api/queries/private-b2b-ops";
import {
  Button,
  ContinuityTopBar,
  EmptyState,
  ErrorRetry,
  LegalFooter,
  PermissionGate,
  SegmentedTabs,
  SkeletonShimmer,
  useToast,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  AuditLogsListView,
  HitlPanelView,
  QaTicketCard,
  QuarantineListView,
} from "./qa-parts";

type OpsTab = "queue" | "quarantine" | "hitl" | "audit";

const OPS_TABS: readonly TabOption<OpsTab>[] = [
  { key: "queue", label: "Hàng đợi QA", testID: "s25-tab-queue" },
  { key: "quarantine", label: "Cách ly", testID: "s25-tab-quarantine" },
  { key: "hitl", label: "HITL", testID: "s25-tab-hitl" },
  { key: "audit", label: "Nhật ký", testID: "s25-tab-audit" },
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

function OpsQaContent(): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();

  const [activeTab, setActiveTab] = useState<OpsTab>("queue");
  const [statusFilter, setStatusFilter] = useState<OpsQaTicketStatusFilter>(null);

  const qaQueueQuery = useOpsQaQueueQuery(statusFilter, {
    enabled: activeTab === "queue",
  });
  const quarantineQuery = useOpsQuarantineQuery(25, 0, {
    enabled: activeTab === "quarantine",
  });
  const hitlSummaryQuery = useHitlSummaryQuery({
    enabled: activeTab === "hitl",
  });
  const auditLogsQuery = useOpsAuditLogsQuery(25, 0, null, {
    enabled: activeTab === "audit",
  });

  const syncMutation = useOpsQaSyncMutation();
  const assignMutation = useOpsAssignTicketMutation();
  const revisionMutation = useOpsSubmitRevisionMutation();
  const decisionMutation = useOpsDecideTicketMutation();
  const hitlMutation = useSubmitHitlFeedbackMutation();

  const isMutatingTicket =
    assignMutation.isPending ||
    revisionMutation.isPending ||
    decisionMutation.isPending;

  const handleSyncQueue = useCallback(async () => {
    try {
      const res = await syncMutation.mutateAsync();
      showToast(`Đã đồng bộ ${res.synced_count} phiếu kiểm định.`, "success");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Không thể đồng bộ hàng đợi QA.", "error");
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
        showToast(err instanceof Error ? err.message : "Không thể gán xử lý.", "error");
      }
    },
    [assignMutation, showToast],
  );

  const handleSubmitRevision = useCallback(
    async (ticketId: string, reason: string, sourceUrl: string) => {
      try {
        await revisionMutation.mutateAsync({
          ticketId,
          payload: {
            reason,
            source_url: sourceUrl || null,
          },
        });
        showToast("Đã gửi bản chỉnh sửa và kích hoạt rà soát.", "success");
      } catch (err) {
        showToast(err instanceof Error ? err.message : "Không thể gửi bản chỉnh sửa.", "error");
      }
    },
    [revisionMutation, showToast],
  );

  const handleDecision = useCallback(
    async (
      ticketId: string,
      decision: "APPROVE_REINGEST" | "KEEP_QUARANTINED",
      note: string,
    ) => {
      try {
        await decisionMutation.mutateAsync({
          ticketId,
          payload: { decision, note },
        });
        showToast(
          decision === "APPROVE_REINGEST"
            ? "Đã phê duyệt tái nạp dữ liệu."
            : "Đã xác nhận giữ cách ly.",
          "success",
        );
      } catch (err) {
        showToast(err instanceof Error ? err.message : "Không thể cập nhật quyết định.", "error");
      }
    },
    [decisionMutation, showToast],
  );

  const handleSubmitHitl = useCallback(
    async (payload: HitlFeedbackRequest): Promise<boolean> => {
      try {
        await hitlMutation.mutateAsync(payload);
        showToast("Đã lưu phản hồi chuyên gia (HITL).", "success");
        return true;
      } catch (err) {
        showToast(err instanceof Error ? err.message : "Không thể gửi phản hồi HITL.", "error");
        return false;
      }
    },
    [hitlMutation, showToast],
  );

  return (
    <View style={{ gap: spacing[3] }}>
      <SegmentedTabs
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
              message={qaQueueQuery.error.message}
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
                onSubmitRevision={(id, reason, url) => {
                  void handleSubmitRevision(id, reason, url);
                }}
                onDecision={(id, decision, note) => {
                  void handleDecision(id, decision, note);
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
            message={quarantineQuery.error.message}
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
            message={hitlSummaryQuery.error.message}
            onRetry={() => {
              void hitlSummaryQuery.refetch();
            }}
          />
        ) : (
          <HitlPanelView
            summary={hitlSummaryQuery.data}
            submitting={hitlMutation.isPending}
            onSubmitFeedback={handleSubmitHitl}
          />
        )
      ) : null}

      {activeTab === "audit" ? (
        auditLogsQuery.isLoading ? (
          <SkeletonShimmer height={120} />
        ) : auditLogsQuery.isError ? (
          <ErrorRetry
            message={auditLogsQuery.error.message}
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
    </View>
  );
}

export function OpsQaScreen(): React.ReactElement {
  const { width } = useWindowDimensions();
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
        subtitle="Vận hành nội bộ · Cách ly, QA, HITL & Nhật ký"
      />

      <ScrollView
        style={styles.flexOne}
        contentInsetAdjustmentBehavior="automatic"
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{
          paddingHorizontal: gutter,
          paddingTop: spacing[3],
          paddingBottom: spacing[8],
          gap: spacing[3],
        }}
      >
        <PermissionGate allowedRoles={["INTERNAL_OPS"]}>
          <OpsQaContent />
        </PermissionGate>

        <LegalFooter showLaws />
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
    minWidth: 0,
  },
  rowBetween: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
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
