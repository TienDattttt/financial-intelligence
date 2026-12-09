import React, { useCallback, useContext } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";
import { useQueryClient } from "@tanstack/react-query";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { ApiError, setPinnedSnapshotId } from "@/api/client";
import {
  FORENSIC_ANALYST_ROLES,
  useForensicInvestigationQuery,
  useStartForensicInvestigationMutation,
} from "@/api/queries/forensic-agent";
import {
  ContinuityTopBar,
  EmptyState,
  LegalFooter,
  PermissionGate,
  useToast,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  formatForensicErrorVi,
  invalidateSnapshotBoundQueries,
} from "./forensic-helpers";
import { InvestigationBody } from "./investigation-body";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export interface InvestigationScreenProps {
  readonly runId?: string | null;
}

function AuthenticatedInvestigationContent({
  cleanRunId,
}: {
  readonly cleanRunId: string;
}): React.ReactElement {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const detailQuery = useForensicInvestigationQuery(cleanRunId);
  const startMutation = useStartForensicInvestigationMutation();

  const handleForceRefresh = useCallback(async () => {
    const detail = detailQuery.data;
    if (!detail || startMutation.isPending) return;
    try {
      const created = await startMutation.mutateAsync({
        ticker: detail.ticker,
        trigger_event_id: detail.trigger_event_id ?? null,
        include_pdf: detail.include_pdf,
        hitl_enabled: detail.hitl_enabled,
        force_refresh: true,
      });
      if (created.snapshot_id) {
        setPinnedSnapshotId(created.snapshot_id);
      }
      showToast("Đã khởi tạo phiên điều tra làm mới.", "success");
      router.replace(`/investigations/${encodeURIComponent(created.run_id)}` as Href);
    } catch (err) {
      if (
        err instanceof ApiError &&
        (err.status === 410 || err.errorCode === "SNAPSHOT_EXPIRED")
      ) {
        setPinnedSnapshotId(null);
        await invalidateSnapshotBoundQueries(queryClient);
      }
      showToast(formatForensicErrorVi(err), "error");
    }
  }, [detailQuery.data, queryClient, router, showToast, startMutation]);

  return (
    <InvestigationBody
      runId={cleanRunId}
      onForceRefresh={() => {
        void handleForceRefresh();
      }}
      forceRefreshing={startMutation.isPending}
      onStartNew={() => router.push("/investigations" as Href)}
    />
  );
}

export function InvestigationScreen({ runId }: InvestigationScreenProps): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, spacing } = useTheme();
  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const cleanRunId = typeof runId === "string" ? runId.trim() : "";
  const isValidUuid = UUID_RE.test(cleanRunId);

  return (
    <View
      testID="forensic-investigation-screen"
      style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}
    >
      <ContinuityTopBar
        variant="push"
        title="Hồ sơ điều tra AI"
        subtitle="Cảnh báo sớm định lượng có kiểm chứng"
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
          <PermissionGate allowedRoles={FORENSIC_ANALYST_ROLES}>
            {isValidUuid ? (
              <AuthenticatedInvestigationContent cleanRunId={cleanRunId} />
            ) : (
              <View style={{ gap: spacing[3] }}>
                <EmptyState
                  testID="forensic-invalid-run-id"
                  title="Mã phiên điều tra không hợp lệ"
                  description="Vui lòng mở danh sách lịch sử điều tra hoặc chọn từ hồ sơ doanh nghiệp."
                  actionLabel="Xem lịch sử điều tra"
                  onAction={() => router.replace("/investigations" as Href)}
                />
                <LegalFooter showLaws />
              </View>
            )}
          </PermissionGate>
        </ScrollView>
      </KeyboardAvoidingView>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
});
