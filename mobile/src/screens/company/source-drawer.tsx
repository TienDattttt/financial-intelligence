import React, { useEffect, useMemo, useRef } from "react";
import { StyleSheet, Text, View } from "react-native";
import { useRouter, type Href } from "expo-router";

import {
  useRatioLineageQuery,
  type CompanyFilingItem,
  type SourceDrawerRequest,
} from "@/api/queries/company";
import { formatNegativeEquityLabel, sanitizeTextVi } from "@/compliance/legal";
import {
  DENOMINATOR_MODE_LABELS_VI,
  PUBLISHED_AT_BASIS_LABELS_VI,
  RATIO_LINEAGE_CATALOG,
  formatAuditOpinionLabelVi,
  formatAuditStatusLabelVi,
  formatDerivationMethodLabelVi,
  formatFormulaVi,
  formatModelRoleLabelVi,
  formatRedFlagCodeLabelVi,
  formatSourceProviderLabelVi,
  formatTaxonomyLabelVi,
  getCatalogRatioLabelVi,
  getRatioStatusFlagMetaVi,
  isCatalogRatioName,
  sanitizeFilingReference,
} from "@/compliance/ratio-lineage-catalog";
import {
  Button,
  ContinuitySheet,
  ContinuitySheetScrollView,
  ErrorRetry,
  FileCheckIcon,
  SkeletonShimmer,
  TT99WarningBanner,
  type ContinuitySheetRef,
} from "@/components";
import { STATEMENT_SCOPE_LABELS, useGlobalContext } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatPeriodLabelVi,
  formatRatioByTypeVi,
} from "@/utils/format-vn";
import {
  LineageComponentCard,
  SourceMetadataRow,
  SourceStatusPill,
} from "./source-drawer-parts";

export interface SourceDrawerProps {
  readonly ticker: string;
  readonly request: SourceDrawerRequest | null;
  readonly filings?: readonly CompanyFilingItem[];
  readonly onClose: () => void;
  readonly testID?: string;
}

function formatAuditStatusSummaryVi(
  auditStatusLabel: string,
  auditOpinionLabel: string | null,
  rawAuditOpinion?: string | null,
): string {
  if (!auditOpinionLabel) {
    return auditStatusLabel;
  }
  const normalizedOpinion = rawAuditOpinion?.trim().toUpperCase();
  if (
    normalizedOpinion === "NOT_APPLICABLE" ||
    auditOpinionLabel === "Không áp dụng kiểm toán"
  ) {
    return auditStatusLabel;
  }
  if (auditStatusLabel.includes("(")) {
    return `${auditStatusLabel} · ${auditOpinionLabel}`;
  }
  return `${auditStatusLabel} (${auditOpinionLabel})`;
}

export function SourceDrawer({
  ticker,
  request,
  filings,
  onClose,
  testID = "s15-source-drawer",
}: SourceDrawerProps): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const { scope, periodType, periodEndDate } = useGlobalContext();
  const sheetRef = useRef<ContinuitySheetRef | null>(null);
  const wasOpenRef = useRef(false);

  useEffect(() => {
    if (request) {
      wasOpenRef.current = true;
      sheetRef.current?.present();
    } else if (wasOpenRef.current) {
      wasOpenRef.current = false;
      sheetRef.current?.dismiss();
    }
  }, [request]);

  const effectiveTicker = request?.ticker ?? ticker;
  const isRatioRequest = Boolean(
    request && request.kind === "ratio" && isCatalogRatioName(request.ratioName),
  );
  const ratioReq = request?.kind === "ratio" ? request : null;

  const lineageQuery = useRatioLineageQuery(
    effectiveTicker,
    ratioReq?.ratioName ?? null,
    {
      scope: ratioReq?.statementScope ?? scope,
      periodType: ratioReq?.periodType ?? periodType,
      periodEndDate:
        ratioReq?.periodEndDate !== undefined ? ratioReq.periodEndDate : periodEndDate,
      enabled: isRatioRequest,
    },
  );

  const matchedFiling = useMemo<CompanyFilingItem | null>(() => {
    if (!filings || filings.length === 0) return null;
    const targetFilingId =
      request?.kind === "ratio"
        ? lineageQuery.data?.anchor_filing_id
        : request?.provenance.filingId;
    if (!targetFilingId) return null;
    return filings.find((f) => f.filing_id === targetFilingId) ?? null;
  }, [filings, lineageQuery.data?.anchor_filing_id, request]);

  const sheetHeader = useMemo(() => {
    if (!request) {
      return { title: undefined, subtitle: undefined };
    }
    if (request.kind === "ratio") {
      const card = lineageQuery.data;
      const title = sanitizeTextVi(
        card?.display_name_vn,
        request.labelVi ?? getCatalogRatioLabelVi(request.ratioName),
      );
      const activeScope = card?.statement_scope ?? request.statementScope ?? scope;
      const activePeriodType = card?.period_type ?? request.periodType ?? periodType;
      const activeEndDate = card?.period_end_date ?? request.periodEndDate ?? periodEndDate;
      const scopeLabel = STATEMENT_SCOPE_LABELS[activeScope] ?? activeScope;
      const periodText = formatPeriodLabelVi(activeEndDate, activePeriodType);
      const taxonomyText = card?.taxonomy_version
        ? ` · ${formatTaxonomyLabelVi(card.taxonomy_version)}`
        : "";
      return {
        title,
        subtitle: `${effectiveTicker.toUpperCase()} · ${periodText} · ${scopeLabel}${taxonomyText}`,
      };
    }

    const p = request.provenance;
    const scopeKey = p.statementScope ?? scope;
    const scopeLabel =
      scopeKey === "CONSOLIDATED" || scopeKey === "SEPARATE"
        ? STATEMENT_SCOPE_LABELS[scopeKey]
        : scopeKey;
    const periodText = p.periodEndDate
      ? formatPeriodLabelVi(p.periodEndDate, p.periodType ?? periodType)
      : "Kỳ hiện hành";
    return {
      title: sanitizeTextVi(request.title, "Chi tiết nguồn dữ liệu"),
      subtitle:
        p.subtitle ?? `${effectiveTicker.toUpperCase()} · ${periodText} · ${scopeLabel}`,
    };
  }, [effectiveTicker, lineageQuery.data, periodEndDate, periodType, request, scope]);

  const handleOpenMethodology = () => {
    onClose();
    router.push("/methodology" as Href);
  };

  const renderRatioBody = () => {
    if (!ratioReq) return null;
    if (lineageQuery.isLoading && !lineageQuery.data) {
      return (
        <View style={{ gap: spacing[3] }}>
          <SkeletonShimmer height={88} />
          <SkeletonShimmer height={124} />
          <SkeletonShimmer height={124} />
        </View>
      );
    }
    if (lineageQuery.isError && !lineageQuery.data) {
      return (
        <ErrorRetry
          testID="s15-lineage-error"
          title="Không thể tải chi tiết nguồn chỉ số"
          message={lineageQuery.error?.message ?? "Vui lòng thử lại."}
          onRetry={() => {
            void lineageQuery.refetch();
          }}
        />
      );
    }

    const card = lineageQuery.data;
    if (!card) return null;

    const statusMeta = getRatioStatusFlagMetaVi(card.status_flag);
    const formatType =
      ratioReq.formatType ?? RATIO_LINEAGE_CATALOG[card.ratio_name]?.formatType ?? "NUMBER";
    const negEquityLabel = formatNegativeEquityLabel(card.status_flag);
    const liveFormattedValue =
      negEquityLabel ??
      (card.ratio_value !== null && card.ratio_value !== undefined
        ? formatRatioByTypeVi(card.ratio_value, formatType)
        : null);
    const formattedValue = liveFormattedValue ?? ratioReq.displayValue ?? "—";
    const denominatorLabel =
      DENOMINATOR_MODE_LABELS_VI[card.denominator_mode] ?? "Chuẩn hóa theo kỳ";
    const anchorRef = sanitizeFilingReference(
      card.anchor_filing_id,
      formatPeriodLabelVi(card.period_end_date, card.period_type),
    );
    const auditStatusLabel = matchedFiling?.audit_status
      ? formatAuditStatusLabelVi(matchedFiling.audit_status)
      : statusMeta.label;
    const auditOpinionLabel = formatAuditOpinionLabelVi(matchedFiling?.audit_opinion);

    return (
      <View style={{ gap: spacing[3] }}>
        <View style={[styles.eyebrowRow, { gap: spacing["1_5"] }]}>
          <FileCheckIcon size={15} color={colors.brand.accentInk} />
          <Text
            style={{
              color: colors.brand.accentInk,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "600",
            }}
          >
            Nguồn dữ liệu chỉ số định lượng
          </Text>
        </View>

        <TT99WarningBanner visible={card.status_flag === "MIXED_TAXONOMY"} />

        <View
          style={[
            styles.summaryBox,
            {
              backgroundColor: colors.surface.canvas,
              borderColor: colors.border.default,
              borderRadius: radius.lg,
              padding: spacing[3],
              gap: spacing[2],
            },
          ]}
        >
          <View style={[styles.summaryTopRow, { gap: spacing[2] }]}>
            <View style={styles.flexOne}>
              <Text
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                }}
              >
                Giá trị công bố
              </Text>
              <Text
                selectable
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.monoKpi.fontSize,
                    lineHeight: typography.scale.monoKpi.lineHeight,
                    fontWeight: "700",
                    marginTop: 2,
                  },
                ]}
              >
                {formattedValue}
              </Text>
            </View>
            <SourceStatusPill label={statusMeta.label} tone={statusMeta.tone} />
          </View>

          <View style={{ gap: 4 }}>
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              Công thức chuẩn hóa
            </Text>
            <Text
              selectable
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                lineHeight: typography.scale.bodyCompact.lineHeight,
              }}
            >
              {formatFormulaVi(card.formula)}
            </Text>
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              {`Phương thức mẫu số: ${denominatorLabel}`}
            </Text>
          </View>
        </View>

        <View style={{ gap: spacing[2] }}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "600",
            }}
          >
            Thành phần tử số
          </Text>
          {card.numerator_components.length === 0 ? (
            <Text
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              Không có thành phần tử số ghi nhận cho lát cắt này.
            </Text>
          ) : (
            card.numerator_components.map((item, idx) => (
              <LineageComponentCard
                key={`num-${item.metric_id}-${item.period_end_date}-${idx}`}
                item={item}
              />
            ))
          )}
        </View>

        <View style={{ gap: spacing[2] }}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "600",
            }}
          >
            Thành phần mẫu số
          </Text>
          {card.denominator_components.length === 0 ? (
            <Text
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
              }}
            >
              Không có thành phần mẫu số ghi nhận cho lát cắt này.
            </Text>
          ) : (
            card.denominator_components.map((item, idx) => (
              <LineageComponentCard
                key={`den-${item.metric_id}-${item.period_end_date}-${idx}`}
                item={item}
              />
            ))
          )}
        </View>

        <View
          style={[
            styles.summaryBox,
            {
              backgroundColor: colors.surface.surface,
              borderColor: colors.border.default,
              borderRadius: radius.md,
              padding: spacing["2_5"],
              gap: spacing[1],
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
            Hồ sơ neo & kiểm chứng
          </Text>
          <SourceMetadataRow label="Mã hồ sơ neo" value={anchorRef} mono />
          <SourceMetadataRow
            label="Trạng thái kiểm toán"
            value={formatAuditStatusSummaryVi(
              auditStatusLabel,
              auditOpinionLabel,
              matchedFiling?.audit_opinion,
            )}
          />
          <SourceMetadataRow
            label="Số hồ sơ nguồn"
            value={`${card.source_filing_ids.length} hồ sơ`}
          />
          {card.orphan_filing_ids.length > 0 ? (
            <Text
              style={{
                color: colors.risk.mid,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                lineHeight: typography.scale.caption.lineHeight,
              }}
            >
              {`Lưu ý: ${card.orphan_filing_ids.length} hồ sơ tham chiếu chưa khớp đầy đủ chi tiết kiểm định.`}
            </Text>
          ) : null}
        </View>
      </View>
    );
  };

  const renderDirectBody = () => {
    if (!request || request.kind === "ratio") return null;
    const p = request.provenance;
    const eyebrowText =
      request.kind === "model"
        ? "Nguồn mô hình định lượng"
        : request.kind === "red_flag"
          ? "Nguồn cảnh báo kế toán"
          : "Nguồn chỉ tiêu báo cáo tài chính";

    const resolvedAuditStatus = p.auditStatus ?? matchedFiling?.audit_status ?? null;
    const resolvedAuditOpinion = p.auditOpinion ?? matchedFiling?.audit_opinion ?? null;
    const resolvedPublishedAt = p.publishedAt ?? matchedFiling?.published_at ?? null;
    const resolvedPublishedBasis =
      p.publishedAtBasis ?? matchedFiling?.published_at_basis ?? null;
    const resolvedProvider = p.sourceProvider ?? matchedFiling?.source_provider ?? null;
    const resolvedTaxonomy = p.taxonomyVersion ?? matchedFiling?.taxonomy_version ?? null;
    const auditOpinionText = formatAuditOpinionLabelVi(resolvedAuditOpinion);

    return (
      <View style={{ gap: spacing[3] }}>
        <View style={[styles.eyebrowRow, { gap: spacing["1_5"] }]}>
          <FileCheckIcon size={15} color={colors.brand.accentInk} />
          <Text
            style={{
              color: colors.brand.accentInk,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "600",
            }}
          >
            {eyebrowText}
          </Text>
        </View>

        <TT99WarningBanner visible={p.comparableAcrossTaxonomy === false} />

        {(p.primaryValue || p.statusLabel || p.explanationVi) ? (
          <View
            style={[
              styles.summaryBox,
              {
                backgroundColor: colors.surface.canvas,
                borderColor: colors.border.default,
                borderRadius: radius.lg,
                padding: spacing[3],
                gap: spacing["1_5"],
              },
            ]}
          >
            {(p.primaryValue || p.statusLabel) ? (
              <View style={[styles.summaryTopRow, { gap: spacing[2] }]}>
                <View style={styles.flexOne}>
                  {p.primaryLabel ? (
                    <Text
                      style={{
                        color: colors.ink.muted,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.caption.fontSize,
                      }}
                    >
                      {p.primaryLabel}
                    </Text>
                  ) : null}
                  {p.primaryValue ? (
                    <Text
                      selectable
                      style={[
                        TABULAR_NUMS_STYLE,
                        {
                          color: colors.ink.primary,
                          fontFamily: typography.fontFamily.monoPrimary,
                          fontSize: typography.scale.monoKpi.fontSize,
                          lineHeight: typography.scale.monoKpi.lineHeight,
                          fontWeight: "700",
                          marginTop: 2,
                        },
                      ]}
                    >
                      {p.primaryValue}
                    </Text>
                  ) : null}
                </View>
                {p.statusLabel ? (
                  <SourceStatusPill label={p.statusLabel} tone={p.statusTone ?? "neutral"} />
                ) : null}
              </View>
            ) : null}

            {p.explanationVi ? (
              <Text
                selectable
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.bodyCompact.fontSize,
                  lineHeight: typography.scale.bodyCompact.lineHeight,
                }}
              >
                {sanitizeTextVi(p.explanationVi, "")}
              </Text>
            ) : null}
            {p.formulaText ? (
              <Text
                selectable
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  lineHeight: typography.scale.caption.lineHeight,
                }}
              >
                {`Phương pháp: ${sanitizeTextVi(p.formulaText, "")}`}
              </Text>
            ) : null}
          </View>
        ) : null}

        <View
          style={[
            styles.summaryBox,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderColor: colors.border.default,
              borderRadius: radius.md,
              padding: spacing["2_5"],
              gap: 5,
            },
          ]}
        >
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "600",
              marginBottom: 2,
            }}
          >
            Thông tin kiểm chứng & xuất xứ
          </Text>
          {p.periodEndDate ? (
            <SourceMetadataRow
              label="Kỳ tham chiếu"
              value={formatPeriodLabelVi(p.periodEndDate, p.periodType ?? periodType)}
            />
          ) : null}
          {resolvedTaxonomy ? (
            <SourceMetadataRow
              label="Chuẩn kế toán"
              value={formatTaxonomyLabelVi(resolvedTaxonomy)}
            />
          ) : null}
          {p.tt200Code ? (
            <SourceMetadataRow label="Mã khoản mục" value={`Mã TT200: ${p.tt200Code}`} mono />
          ) : null}
          {p.tt99Code && p.tt99Code !== p.tt200Code ? (
            <SourceMetadataRow
              label="Mã đối chiếu TT99"
              value={`Mã TT99: ${p.tt99Code}`}
              mono
            />
          ) : null}
          {p.modelVersion ? (
            <SourceMetadataRow label="Phiên bản mô hình" value={p.modelVersion} mono />
          ) : null}
          {p.modelRole ? (
            <SourceMetadataRow
              label="Vai trò mô hình"
              value={formatModelRoleLabelVi(p.modelRole)}
            />
          ) : null}
          {p.flagCode ? (
            <SourceMetadataRow
              label="Mã quy tắc"
              value={formatRedFlagCodeLabelVi(p.flagCode)}
            />
          ) : null}
          {p.filingId ? (
            <SourceMetadataRow
              label="Hồ sơ neo"
              value={sanitizeFilingReference(p.filingId)}
              mono
            />
          ) : null}
          {resolvedAuditStatus ? (
            <SourceMetadataRow
              label="Trạng thái kiểm toán"
              value={formatAuditStatusSummaryVi(
                formatAuditStatusLabelVi(resolvedAuditStatus),
                auditOpinionText,
                resolvedAuditOpinion,
              )}
            />
          ) : null}
          {resolvedProvider ? (
            <SourceMetadataRow
              label="Nguồn dữ liệu"
              value={formatSourceProviderLabelVi(resolvedProvider)}
            />
          ) : null}
          {p.derivationMethod ? (
            <SourceMetadataRow
              label="Phương thức tổng hợp"
              value={formatDerivationMethodLabelVi(p.derivationMethod)}
            />
          ) : null}
          {resolvedPublishedAt ? (
            <SourceMetadataRow
              label="Ngày công bố"
              value={formatDateVi(resolvedPublishedAt)}
              mono
            />
          ) : null}
          {resolvedPublishedBasis ? (
            <SourceMetadataRow
              label="Căn cứ ngày công bố"
              value={
                PUBLISHED_AT_BASIS_LABELS_VI[resolvedPublishedBasis] ??
                "Theo hồ sơ công bố"
              }
            />
          ) : null}
          {p.effectiveAvailableAt ? (
            <SourceMetadataRow
              label="Ngày hiệu lực PIT"
              value={formatDateVi(p.effectiveAvailableAt)}
              mono
            />
          ) : null}
          {p.payloadSha256 ? (
            <SourceMetadataRow label="SHA-256" value={p.payloadSha256} mono />
          ) : null}
        </View>

        {p.evidenceItems && p.evidenceItems.length > 0 ? (
          <View
            style={[
              styles.summaryBox,
              {
                backgroundColor: colors.surface.surface,
                borderColor: colors.border.default,
                borderRadius: radius.md,
                padding: spacing["2_5"],
                gap: 5,
              },
            ]}
          >
            <Text
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                fontWeight: "600",
                marginBottom: 2,
              }}
            >
              Bằng chứng định lượng đi kèm
            </Text>
            {p.evidenceItems.map((entry, idx) => (
              <SourceMetadataRow
                key={`${entry.label}-${idx}`}
                label={entry.label}
                value={entry.value}
                mono={entry.mono}
              />
            ))}
          </View>
        ) : null}

        {p.notes && p.notes.length > 0 ? (
          <View style={{ gap: 4 }}>
            {p.notes.map((note, idx) => (
              <Text
                key={idx}
                style={{
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  lineHeight: typography.scale.caption.lineHeight,
                }}
              >
                {`• ${sanitizeTextVi(note, "")}`}
              </Text>
            ))}
          </View>
        ) : null}
      </View>
    );
  };

  return (
    <ContinuitySheet
      sheetRef={sheetRef}
      snapPoints={["54%", "92%"]}
      initialSnapIndex={0}
      title={sheetHeader.title}
      subtitle={sheetHeader.subtitle}
      onDismiss={onClose}
      testID={request ? testID : undefined}
    >
      {request ? (
        <ContinuitySheetScrollView
          contentContainerStyle={{
            paddingHorizontal: spacing[4],
            paddingTop: spacing[3],
            paddingBottom: spacing[6],
            gap: spacing[3],
          }}
        >
          {request.kind === "ratio" ? renderRatioBody() : renderDirectBody()}
          <Button
            testID="s15-methodology-btn"
            title="Xem từ điển & phương pháp luận →"
            variant="secondary"
            size="sm"
            onPress={handleOpenMethodology}
          />
        </ContinuitySheetScrollView>
      ) : null}
    </ContinuitySheet>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1 },
  eyebrowRow: { flexDirection: "row", alignItems: "center" },
  summaryBox: { borderWidth: 1, borderCurve: "continuous" },
  summaryTopRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
  },
});
