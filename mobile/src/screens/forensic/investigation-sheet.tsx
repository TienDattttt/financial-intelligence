import React, { useCallback, useContext, useEffect, useRef, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useRouter, type Href } from "expo-router";
import { useQueryClient } from "@tanstack/react-query";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { ApiError, setPinnedSnapshotId } from "@/api/client";
import {
  FORENSIC_INVESTIGATIONS_KEY,
  useForensicInvestigationsQuery,
  useStartForensicInvestigationMutation,
} from "@/api/queries/forensic-agent";
import {
  Button,
  ChevronRightIcon,
  ContinuitySheet,
  ContinuitySheetScrollView,
  LegalFooter,
  PdplCheckbox,
  SkeletonShimmer,
  useToast,
  type ContinuitySheetRef,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";
import {
  RUN_STATUS_META,
  formatDateTimeVi,
  formatForensicErrorVi,
} from "./forensic-helpers";
import { InvestigationBody } from "./investigation-body";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };
const SHEET_SNAP_POINTS: (string | number)[] = ["58%", "92%"];

export interface InvestigationSheetProps {
  readonly visible: boolean;
  readonly ticker: string;
  readonly triggerEventId?: string | null;
  readonly initialRunId?: string | null;
  readonly onClose: () => void;
  readonly testID?: string;
}

export function InvestigationSheet({
  visible,
  ticker,
  triggerEventId = null,
  initialRunId = null,
  onClose,
  testID = "forensic-investigation-sheet",
}: InvestigationSheetProps): React.ReactElement | null {
  const router = useRouter();
  const queryClient = useQueryClient();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const sheetRef = useRef<ContinuitySheetRef | null>(null);

  const [activeRunId, setActiveRunId] = useState<string | null>(initialRunId);
  const [includePdf, setIncludePdf] = useState(true);
  const [hitlEnabled, setHitlEnabled] = useState(true);
  const [startError, setStartError] = useState<string | null>(null);
  const [isSnapshotExpired, setIsSnapshotExpired] = useState(false);

  const resetSignature = `${ticker}|${triggerEventId ?? ""}|${initialRunId ?? ""}|${visible ? "1" : "0"}`;
  const [prevResetSig, setPrevResetSig] = useState<string>(resetSignature);
  if (prevResetSig !== resetSignature) {
    setPrevResetSig(resetSignature);
    setActiveRunId(initialRunId ?? null);
    setStartError(null);
    setIsSnapshotExpired(false);
  }

  const startGenRef = useRef<number>(0);
  const liveCtxRef = useRef<{ visible: boolean; ticker: string }>({ visible, ticker });
  useEffect(() => {
    liveCtxRef.current = { visible, ticker };
    startGenRef.current += 1;
  }, [ticker, triggerEventId, visible]);

  useEffect(() => {
    if (visible) {
      sheetRef.current?.present();
    } else {
      sheetRef.current?.dismiss();
    }
  }, [visible]);

  const listQuery = useForensicInvestigationsQuery(
    { ticker, triggerEventId, limit: 5, offset: 0 },
    { enabled: visible && !activeRunId },
  );
  const startMutation = useStartForensicInvestigationMutation();

  const handleStart = useCallback(
    async (forceRefresh = false) => {
      if (startMutation.isPending) return;
      const targetTicker = ticker;
      const gen = ++startGenRef.current;
      setStartError(null);
      setIsSnapshotExpired(false);
      try {
        const created = await startMutation.mutateAsync({
          ticker: targetTicker,
          trigger_event_id: triggerEventId ?? null,
          include_pdf: includePdf,
          hitl_enabled: hitlEnabled,
          force_refresh: forceRefresh,
        });
        if (
          startGenRef.current !== gen ||
          !liveCtxRef.current.visible ||
          liveCtxRef.current.ticker !== targetTicker
        ) {
          return;
        }
        if (created.snapshot_id) {
          setPinnedSnapshotId(created.snapshot_id);
        }
        setActiveRunId(created.run_id);
        showToast(
          created.cached
            ? "Đã mở hồ sơ điều tra hiện có cho phiên bản dữ liệu hiện hành."
            : "Đã khởi tạo phiên điều tra cảnh báo sớm AI.",
          "success",
        );
      } catch (err) {
        if (startGenRef.current !== gen) return;
        const expired =
          err instanceof ApiError &&
          (err.status === 410 || err.errorCode === "SNAPSHOT_EXPIRED");
        setIsSnapshotExpired(expired);
        const msg = formatForensicErrorVi(err);
        setStartError(msg);
        showToast(msg, "error");
      }
    },
    [hitlEnabled, includePdf, showToast, startMutation, ticker, triggerEventId],
  );

  const handleRefreshSnapshot = useCallback(async () => {
    setPinnedSnapshotId(null);
    setStartError(null);
    setIsSnapshotExpired(false);
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["health"] }),
      queryClient.invalidateQueries({ queryKey: ["meta-periods"] }),
      queryClient.invalidateQueries({ queryKey: ["overview"] }),
      queryClient.invalidateQueries({ queryKey: ["company", ticker.trim().toUpperCase()] }),
      queryClient.invalidateQueries({ queryKey: FORENSIC_INVESTIGATIONS_KEY }),
    ]);
    showToast("Đã làm mới phiên bản dữ liệu. Vui lòng khởi tạo lại điều tra.", "info");
  }, [queryClient, showToast, ticker]);

  const handleOpenFullScreen = useCallback(() => {
    if (!activeRunId) return;
    const targetRunId = activeRunId;
    sheetRef.current?.dismiss();
    onClose();
    router.push(`/investigations/${encodeURIComponent(targetRunId)}` as Href);
  }, [activeRunId, onClose, router]);

  const recentRuns = listQuery.data?.items ?? [];

  return (
    <ContinuitySheet
      sheetRef={sheetRef}
      snapPoints={SHEET_SNAP_POINTS}
      initialSnapIndex={1}
      title={`Điều tra AI · ${ticker.toUpperCase()}`}
      subtitle="Phân tích cảnh báo sớm định lượng có kiểm chứng"
      onDismiss={onClose}
      testID={testID}
    >
      <ContinuitySheetScrollView
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{
          paddingHorizontal: spacing[4],
          paddingTop: spacing[3],
          paddingBottom: spacing[6] + insets.bottom,
          gap: spacing[3],
        }}
      >
        {!visible ? null : activeRunId ? (
          <InvestigationBody
            runId={activeRunId}
            inSheet
            onOpenFullScreen={handleOpenFullScreen}
            onStartNew={() => setActiveRunId(null)}
            onForceRefresh={() => {
              void handleStart(true);
            }}
            forceRefreshing={startMutation.isPending}
          />
        ) : (
          <>
            <View
              style={[
                styles.card,
                { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing[3], gap: spacing[2] },
              ]}
            >
              <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700" }}>
                Khởi tạo phiên điều tra mới
              </Text>
              <PdplCheckbox
                testID="forensic-opt-include-pdf"
                checked={includePdf}
                onToggle={() => setIncludePdf((prev) => !prev)}
                title="Đối chiếu công văn giải trình PDF"
                description="Trích xuất có chọn lọc tối đa 4 trang công văn liên quan theo đúng ngày công bố PIT."
              />
              <PdplCheckbox
                testID="forensic-opt-hitl-enabled"
                checked={hitlEnabled}
                onToggle={() => setHitlEnabled((prev) => !prev)}
                title="Tạm dừng chờ thẩm định (HITL)"
                description="Cho phép rà soát kết quả sơ bộ và điều chỉnh kịch bản sốc trước khi chứng thực."
              />

              {startError ? (
                <View style={{ gap: spacing[2] }}>
                  <Text
                    testID="forensic-start-error"
                    accessibilityRole="alert"
                    selectable
                    style={{ color: colors.risk.high, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}
                  >
                    {startError}
                  </Text>
                  {isSnapshotExpired ? (
                    <Button
                      testID="forensic-snapshot-refresh-btn"
                      title="Tải lại dữ liệu mới nhất"
                      variant="secondary"
                      size="sm"
                      onPress={() => {
                        void handleRefreshSnapshot();
                      }}
                    />
                  ) : null}
                </View>
              ) : null}

              <Button
                testID="forensic-start-btn"
                title={`Điều tra ${ticker.toUpperCase()}`}
                variant="primary"
                size="md"
                fullWidth
                loading={startMutation.isPending}
                onPress={() => {
                  void handleStart(false);
                }}
              />
            </View>

            {listQuery.isLoading ? (
              <SkeletonShimmer height={72} />
            ) : recentRuns.length > 0 ? (
              <View style={{ gap: spacing[2] }}>
                <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.cardTitle.fontSize, fontWeight: "700" }}>
                  Phiên điều tra gần đây
                </Text>
                {recentRuns.map((run) => (
                  <Pressable
                    key={run.run_id}
                    testID={`forensic-recent-run-${run.run_id}`}
                    onPress={() => setActiveRunId(run.run_id)}
                    accessibilityRole="button"
                    accessibilityLabel={`Mở phiên điều tra ${run.ticker} trạng thái ${RUN_STATUS_META[run.status].labelVi}`}
                    style={({ pressed }) => [
                      styles.recentRow,
                      {
                        backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
                        borderColor: colors.border.default,
                        borderRadius: radius.md,
                        padding: spacing[3],
                      },
                    ]}
                  >
                    <View style={styles.flexOne}>
                      <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "600" }}>
                        {RUN_STATUS_META[run.status].labelVi}
                      </Text>
                      <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
                        {formatDateTimeVi(run.created_at)}
                      </Text>
                    </View>
                    <ChevronRightIcon size={16} color={colors.ink.subtle} />
                  </Pressable>
                ))}
              </View>
            ) : null}

            <LegalFooter showLaws />
          </>
        )}
      </ContinuitySheetScrollView>
    </ContinuitySheet>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  recentRow: { flexDirection: "row", alignItems: "center", borderWidth: 1, borderCurve: "continuous", minHeight: 48 },
});
