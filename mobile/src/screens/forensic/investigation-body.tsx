import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ActivityIndicator, StyleSheet, Text, View } from "react-native";

import { ApiError } from "@/api/client";
import {
  generateIdempotencyKey,
  useForensicInvestigationQuery,
  useResumeForensicInvestigationMutation,
  type ResumeInvestigationRequest,
} from "@/api/queries/forensic-agent";
import { useSession } from "@/auth/session-provider";
import { Button, ErrorRetry, LegalFooter, SkeletonShimmer, useToast } from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";
import { AbstentionsSection } from "./dossier-sections";
import { AtomicClaimsList, DossierView } from "./dossier-view";
import {
  RUN_STATUS_META,
  formatDateTimeVi,
  formatErrorCodeDetailVi,
  formatExecutionModeLabelVi,
  formatForensicErrorVi,
  type SemanticTone,
} from "./forensic-helpers";
import { parseCertifiedDossier, parseInterruptPayload } from "./forensic-parsers";
import { HitlReviewCard } from "./hitl-review-card";
import { ToolTraceList } from "./tool-trace-list";

export interface InvestigationBodyProps {
  readonly runId: string;
  readonly inSheet?: boolean;
  readonly onOpenFullScreen?: () => void;
  readonly onStartNew?: () => void;
  readonly onForceRefresh?: () => void;
  readonly forceRefreshing?: boolean;
}

export function InvestigationBody({
  runId,
  inSheet = false,
  onOpenFullScreen,
  onStartNew,
  onForceRefresh,
  forceRefreshing = false,
}: InvestigationBodyProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const session = useSession();

  const detailQuery = useForensicInvestigationQuery(runId);
  const resumeMutation = useResumeForensicInvestigationMutation();
  const [resumeError, setResumeError] = useState<string | null>(null);
  const lastSubmitRef = useRef<{ sig: string; key: string } | null>(null);

  useEffect(() => {
    lastSubmitRef.current = null;
  }, [runId]);

  const detail = detailQuery.data;
  const parsedDossier = useMemo(() => parseCertifiedDossier(detail?.dossier), [detail?.dossier]);
  const parsedInterrupt = useMemo(
    () => parseInterruptPayload(detail?.interrupt_payload),
    [detail?.interrupt_payload],
  );

  const handleResume = useCallback(
    async (payload: ResumeInvestigationRequest) => {
      setResumeError(null);
      const sig = `${runId}:${JSON.stringify(payload)}`;
      const idempotencyKey =
        lastSubmitRef.current?.sig === sig
          ? lastSubmitRef.current.key
          : generateIdempotencyKey("hitl");
      lastSubmitRef.current = { sig, key: idempotencyKey };
      try {
        const res = await resumeMutation.mutateAsync({ runId, payload, idempotencyKey });
        lastSubmitRef.current = null;
        showToast(
          res.status === "CANCELLED"
            ? "Đã hủy phiên điều tra."
            : "Đã gửi quyết định thẩm định thành công.",
          "success",
        );
      } catch (err) {
        if (
          err instanceof ApiError &&
          err.status === 409 &&
          err.errorCode === "IDEMPOTENCY_CONFLICT"
        ) {
          lastSubmitRef.current = null;
        }
        const msg = formatForensicErrorVi(err);
        setResumeError(msg);
        showToast(msg, "error");
      }
    },
    [resumeMutation, runId, showToast],
  );

  if (detailQuery.isLoading && !detail) {
    return (
      <View testID="forensic-detail-loading" style={{ gap: spacing[3] }}>
        <SkeletonShimmer height={76} />
        <SkeletonShimmer height={140} />
      </View>
    );
  }

  if (detailQuery.isError && !detail) {
    return (
      <View style={{ gap: spacing[3] }}>
        <ErrorRetry
          testID="forensic-detail-error"
          title="Không thể tải hồ sơ điều tra"
          message={formatForensicErrorVi(detailQuery.error)}
          onRetry={() => {
            void detailQuery.refetch();
          }}
        />
        <LegalFooter showLaws />
      </View>
    );
  }

  if (!detail) {
    return <LegalFooter showLaws />;
  }

  const statusMeta = RUN_STATUS_META[detail.status];
  const tonePalette = (tone: SemanticTone) => {
    if (tone === "low") return { bg: colors.risk.lowSoft, fg: colors.risk.low };
    if (tone === "mid") return { bg: colors.risk.midSoft, fg: colors.risk.mid };
    if (tone === "high") return { bg: colors.risk.highSoft, fg: colors.risk.high };
    if (tone === "accent") return { bg: colors.brand.accentSoft, fg: colors.brand.accentInk };
    return { bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
  };
  const sColors = tonePalette(statusMeta.tone);
  const isPolling =
    detail.status === "PENDING" ||
    detail.status === "RUNNING" ||
    detail.status === "RESUME_PENDING";
  const isTerminal =
    detail.status === "COMPLETED" ||
    detail.status === "ABSTAINED" ||
    detail.status === "FAILED" ||
    detail.status === "CANCELLED";

  return (
    <View testID="forensic-investigation-body" style={{ gap: spacing[3] }}>
      <View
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
          <View style={[styles.badgeCluster, { gap: spacing["1_5"] }]}>
            <View style={[styles.pill, { backgroundColor: colors.brand.primary, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: 2 }]}>
              <Text style={[TABULAR_NUMS_STYLE, { color: colors.brand.primaryForeground, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }]}>
                {detail.ticker}
              </Text>
            </View>
            <View testID="forensic-run-status-badge" style={[styles.pill, { backgroundColor: sColors.bg, borderRadius: radius.sm, paddingHorizontal: spacing[2], paddingVertical: 2 }]}>
              <Text style={{ color: sColors.fg, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize, fontWeight: "700" }}>
                {statusMeta.labelVi}
              </Text>
            </View>
          </View>
          <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.caption.fontSize }]}>
            {formatDateTimeVi(detail.updated_at)}
          </Text>
        </View>

        <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.caption.fontSize }}>
          {`${formatExecutionModeLabelVi(detail.execution_mode)} · Cập nhật định lượng`}
        </Text>

        {onOpenFullScreen || onStartNew || (isTerminal && onForceRefresh) ? (
          <View style={[styles.actionRow, { gap: spacing[2] }]}>
            {onOpenFullScreen ? (
              <Button
                testID="forensic-open-fullscreen-btn"
                title="Mở toàn màn hình"
                variant="secondary"
                size="sm"
                onPress={onOpenFullScreen}
                style={styles.flexOne}
              />
            ) : null}
            {isTerminal && onForceRefresh ? (
              <Button
                testID="forensic-force-refresh-btn"
                title="Làm mới"
                variant="secondary"
                size="sm"
                loading={forceRefreshing}
                onPress={onForceRefresh}
              />
            ) : null}
            {onStartNew ? (
              <Button
                testID="forensic-back-to-list-btn"
                title="Phiên khác"
                variant="ghost"
                size="sm"
                onPress={onStartNew}
              />
            ) : null}
          </View>
        ) : null}
      </View>

      {isPolling ? (
        <View
          testID="forensic-polling-banner"
          style={[styles.pollingRow, { backgroundColor: colors.brand.accentSoft, borderColor: colors.brand.accentInk, borderRadius: radius.md, padding: spacing[3], gap: spacing[2] }]}
        >
          <ActivityIndicator size="small" color={colors.brand.accentInk} />
          <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, flex: 1 }}>
            Hệ thống đang tổng hợp dữ liệu tài chính và kiểm chứng định lượng tự động...
          </Text>
        </View>
      ) : null}

      {detail.status === "AWAITING_HUMAN" ? (
        <>
          <HitlReviewCard
            key={detail.run_id}
            payload={parsedInterrupt}
            expiresAt={detail.awaiting_human_expires_at}
            userRole={session.user?.role}
            submitting={resumeMutation.isPending}
            errorMessage={resumeError}
            inSheet={inSheet}
            onSubmit={(req) => {
              void handleResume(req);
            }}
          />
          {parsedInterrupt ? (
            <>
              <AtomicClaimsList
                claims={parsedInterrupt.claims}
                headingPrefix="Luận điểm sơ bộ đã kiểm chứng"
              />
              <AbstentionsSection abstentions={parsedInterrupt.abstentions} />
            </>
          ) : null}
        </>
      ) : null}

      {parsedDossier ? (
        <DossierView dossier={parsedDossier} executionMode={detail.execution_mode} />
      ) : null}

      {(detail.status === "FAILED" || detail.status === "CANCELLED") && !parsedDossier ? (
        <View style={[styles.card, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing[3], gap: spacing[1] }]}>
          <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.cardTitle.fontSize, fontWeight: "700" }}>
            {detail.status === "CANCELLED" ? "Phiên điều tra đã được hủy" : "Phiên điều tra không thể hoàn tất"}
          </Text>
          <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize }}>
            {detail.status === "CANCELLED"
              ? "Bạn có thể khởi tạo phiên điều tra mới khi cần phân tích lại."
              : formatErrorCodeDetailVi(detail.error_code) ??
                "Hệ thống chưa thể hoàn tất bước kiểm chứng. Vui lòng thử tạo phiên điều tra mới sau ít phút."}
          </Text>
        </View>
      ) : null}

      <ToolTraceList steps={detail.steps ?? []} />
      {!parsedDossier ? <LegalFooter showLaws /> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  card: { borderWidth: 1, borderCurve: "continuous" },
  rowBetween: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  badgeCluster: { flexDirection: "row", alignItems: "center", flexWrap: "wrap" },
  pill: { borderCurve: "continuous" },
  actionRow: { flexDirection: "row", alignItems: "center" },
  pollingRow: { flexDirection: "row", alignItems: "center", borderWidth: 1, borderCurve: "continuous" },
});
