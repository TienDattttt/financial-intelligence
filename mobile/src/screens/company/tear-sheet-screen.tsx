import React, { useCallback, useContext, useMemo, useState } from "react";
import { ScrollView, StyleSheet, Text, View, useWindowDimensions } from "react-native";
import { useRouter, type Href } from "expo-router";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { ApiError } from "@/api/client";
import {
  isValidCompanyTicker,
  normalizeCompanyTicker,
  useCompanyBenchmarksSummaryQuery,
  useCompanyFilingsQuery,
  useCompanyMarketOverlayQuery,
  useCompanyProfileQuery,
} from "@/api/queries/company";
import { useSession } from "@/auth/session-provider";
import {
  COMPLIANCE_DISCLAIMER_VI,
  COMPLIANCE_LAW_REFERENCES_VI,
  isTt99BridgeActive,
  sanitizeTextVi,
} from "@/compliance/legal";
import {
  ALTMAN_ZONE_LABELS_VI,
  formatAuditOpinionLabelVi,
  formatAuditStatusLabelVi,
  formatMertonDtdFlagLabelVi,
  formatRedFlagCodeLabelVi,
  formatTaxonomyLabelVi,
  getBeneishFlagMetaVi,
  sanitizeFilingReference,
} from "@/compliance/ratio-lineage-catalog";
import {
  Button,
  ContinuityTopBar,
  EmptyState,
  ErrorRetry,
  LegalFooter,
  RiskTierBadge,
  TT99WarningBanner,
  useToast,
} from "@/components";
import {
  ShapWaterfallSvg,
  buildShapWaterfallDrivers,
} from "@/components/charts/shap-waterfall-svg";
import { STATEMENT_SCOPE_LABELS, useGlobalContext } from "@/context/global-context";
import { ThemeProvider, useTheme } from "@/theme/theme-context";
import { LIGHT_COLORS } from "@/theme/tokens.generated";
import {
  TABULAR_NUMS_STYLE,
  formatDateVi,
  formatIntegerVi,
  formatNumberVi,
  formatPercentVi,
  formatPeriodLabelVi,
  formatRatioByTypeVi,
} from "@/utils/format-vn";
import {
  triggerErrorHaptic,
  triggerPrimaryActionHaptic,
  triggerSuccessHaptic,
} from "@/utils/haptics";
import {
  formatAuditStatusSummaryVi,
  formatBenchmarkCompanyValueVi,
  formatMarketPbValueVi,
  isExcludedCorporateEntity,
  parseShapExplanation,
  selectActiveFiling,
  selectActiveRedFlags,
  selectLatestMlScore,
  selectLatestRatioRow,
  selectMertonOverlayPoint,
} from "./company-dossier-utils";
import { DossierLoadingSkeleton, FinancialInstitutionNotice } from "./dossier-header";
import { exportCompanyXlsxFile, exportTearSheetPdf } from "./tear-sheet-export";
import { buildTearSheetHtml } from "./tear-sheet-html";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

export interface TearSheetScreenProps {
  readonly ticker?: string | null;
}

export function TearSheetScreen({
  ticker: rawTickerProp,
}: TearSheetScreenProps): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const session = useSession();
  const { scope, periodType, periodEndDate } = useGlobalContext();

  const normalizedTicker = useMemo(
    () => normalizeCompanyTicker(rawTickerProp),
    [rawTickerProp],
  );
  const validTicker = isValidCompanyTicker(normalizedTicker);

  const [isExportingPdf, setIsExportingPdf] = useState(false);
  const [isExportingXlsx, setIsExportingXlsx] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [bulkheadRetry, setBulkheadRetry] = useState(false);

  const profileQuery = useCompanyProfileQuery(normalizedTicker, { enabled: validTicker });
  const profile = profileQuery.data;

  const isExcluded = useMemo(
    () => (validTicker ? isExcludedCorporateEntity(normalizedTicker, profile) : false),
    [normalizedTicker, profile, validTicker],
  );
  const canFetchCorporateData = validTicker && Boolean(profile) && !isExcluded;

  const filingsQuery = useCompanyFilingsQuery(normalizedTicker, {
    enabled: canFetchCorporateData,
  });
  const benchmarksQuery = useCompanyBenchmarksSummaryQuery(normalizedTicker, {
    periodEndDate,
    enabled: canFetchCorporateData,
  });
  const marketOverlayQuery = useCompanyMarketOverlayQuery(normalizedTicker, {
    enabled: canFetchCorporateData,
  });

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const filings = useMemo(
    () => filingsQuery.data?.items ?? [],
    [filingsQuery.data?.items],
  );
  const benchmarks = useMemo(
    () => benchmarksQuery.data?.items ?? [],
    [benchmarksQuery.data?.items],
  );

  const latestMl = useMemo(
    () => selectLatestMlScore(profile?.ml_scores, periodEndDate),
    [periodEndDate, profile?.ml_scores],
  );
  const activePeriodEnd = periodEndDate ?? latestMl?.period_end_date ?? null;
  const activeRatioRow = useMemo(
    () => selectLatestRatioRow(profile?.ratios_table, activePeriodEnd),
    [activePeriodEnd, profile?.ratios_table],
  );
  const latestFiling = useMemo(
    () => selectActiveFiling(filings, latestMl?.filing_id, activePeriodEnd),
    [activePeriodEnd, filings, latestMl?.filing_id],
  );
  const periodLabel = formatPeriodLabelVi(activePeriodEnd, periodType);
  const scopeLabel = STATEMENT_SCOPE_LABELS[scope];

  const shap = useMemo(() => parseShapExplanation(latestMl), [latestMl]);
  const shapDrivers = useMemo(() => buildShapWaterfallDrivers(shap, 3), [shap]);

  const mertonPoint = useMemo(
    () => selectMertonOverlayPoint(marketOverlayQuery.data),
    [marketOverlayQuery.data],
  );
  const mertonDtd =
    typeof mertonPoint?.merton_dtd === "number" && Number.isFinite(mertonPoint.merton_dtd)
      ? mertonPoint.merton_dtd
      : null;
  const naiveEdf =
    typeof mertonPoint?.naive_edf === "number" && Number.isFinite(mertonPoint.naive_edf)
      ? mertonPoint.naive_edf
      : null;

  const isTt99Active = useMemo(() => {
    if (!profile) return false;
    return isTt99BridgeActive(
      [
        ...(profile.latest_taxonomy_version
          ? [{ taxonomy_version: profile.latest_taxonomy_version }]
          : []),
        ...(profile.growth_series ?? []),
        ...filings,
      ],
      null,
      profile.latest_quality_status ?? null,
    );
  }, [filings, profile]);

  const activeRedFlags = useMemo(
    () => selectActiveRedFlags(profile?.red_flags, activePeriodEnd),
    [activePeriodEnd, profile?.red_flags],
  );

  const tearSheetHtml = useMemo(() => {
    if (!profile) return "";
    return buildTearSheetHtml({
      profile,
      scope,
      periodType,
      periodEndDate: activePeriodEnd,
      benchmarks,
      filings,
      marketOverlay: marketOverlayQuery.data ?? null,
    });
  }, [
    activePeriodEnd,
    benchmarks,
    filings,
    marketOverlayQuery.data,
    periodType,
    profile,
    scope,
  ]);

  const handleExportPdf = useCallback(async () => {
    if (!profile || !tearSheetHtml || isExportingPdf) return;
    setIsExportingPdf(true);
    void triggerPrimaryActionHaptic();
    try {
      const outcome = await exportTearSheetPdf({
        ticker: profile.ticker,
        html: tearSheetHtml,
      });
      void triggerSuccessHaptic();
      showToast(
        outcome.status === "printed"
          ? `Đã mở hộp thoại in PDF cho ${profile.ticker}.`
          : `Đã tạo bản PDF Tear-Sheet cho ${profile.ticker}.`,
        "success",
      );
    } catch (err) {
      void triggerErrorHaptic();
      showToast(
        err instanceof Error && err.message
          ? err.message
          : "Không thể tạo file PDF Tear-Sheet.",
        "error",
      );
    } finally {
      setIsExportingPdf(false);
    }
  }, [isExportingPdf, profile, showToast, tearSheetHtml]);

  const handleExportXlsx = useCallback(async () => {
    if (!profile || isExportingXlsx) return;
    if (!session.isAuthenticated) {
      setAuthRequired(true);
      void triggerErrorHaptic();
      showToast(
        "Cần đăng nhập tài khoản để tải bảng tính Excel (.xlsx).",
        "error",
      );
      return;
    }

    setIsExportingXlsx(true);
    setAuthRequired(false);
    setBulkheadRetry(false);
    void triggerPrimaryActionHaptic();
    try {
      const outcome = await exportCompanyXlsxFile({
        ticker: profile.ticker,
        scope,
        periodType,
        periodEndDate: activePeriodEnd,
        periodsLimit: 20,
      });
      void triggerSuccessHaptic();
      showToast(`Đã tải bảng tính ${outcome.filename}`, "success");
    } catch (err) {
      void triggerErrorHaptic();
      if (err instanceof ApiError) {
        if (err.status === 401) {
          setAuthRequired(true);
          showToast(
            "Phiên đăng nhập chưa hợp lệ (HTTP 401). Vui lòng đăng nhập để tải XLSX.",
            "error",
          );
          return;
        }
        if (err.status === 429) {
          showToast(
            "Bạn đã đạt hạn mức tải bảng tính Excel hôm nay (HTTP 429). Vui lòng thử lại sau.",
            "error",
          );
          return;
        }
        if (err.status === 503) {
          setBulkheadRetry(true);
          showToast(
            "Hệ thống xuất Excel đang bận xử lý (HTTP 503). Vui lòng bấm thử lại sau giây lát.",
            "error",
          );
          return;
        }
      }
      showToast(
        err instanceof Error && err.message
          ? err.message
          : "Không thể tải bảng tính XLSX.",
        "error",
      );
    } finally {
      setIsExportingXlsx(false);
    }
  }, [
    activePeriodEnd,
    isExportingXlsx,
    periodType,
    profile,
    scope,
    session.isAuthenticated,
    showToast,
  ]);

  if (!validTicker) {
    return (
      <View
        testID="s14-tear-sheet-screen"
        style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}
      >
        <ContinuityTopBar variant="push" title="Tear-Sheet A4" />
        <View style={{ paddingHorizontal: gutter, paddingTop: spacing[4], gap: spacing[3] }}>
          <EmptyState
            title="Mã chứng khoán không hợp lệ"
            description="Vui lòng chọn một doanh nghiệp phi tài chính hợp lệ trước khi xuất Tear-Sheet."
            actionLabel="Mở Sàng lọc DN"
            onAction={() => router.push("/(tabs)/screener" as Href)}
          />
          <LegalFooter />
        </View>
      </View>
    );
  }

  const is404Error =
    profileQuery.isError &&
    profileQuery.error instanceof ApiError &&
    profileQuery.error.status === 404;
  const cleanCompanyName = sanitizeTextVi(profile?.company_name_vn, normalizedTicker);
  const showGuestOrAuthPrompt = !session.isAuthenticated || authRequired;

  return (
    <View
      testID="s14-tear-sheet-screen"
      style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}
    >
      <ContinuityTopBar
        variant="push"
        title={`Tear-Sheet · ${normalizedTicker}`}
        subtitle="Chuẩn A4 · Nền sáng"
      />

      {profileQuery.isLoading && !profile ? (
        <DossierLoadingSkeleton gutter={gutter} />
      ) : profileQuery.isError && !profile ? (
        <ScrollView
          style={styles.flexOne}
          contentInsetAdjustmentBehavior="automatic"
          contentContainerStyle={{
            paddingHorizontal: gutter,
            paddingTop: spacing[3],
            paddingBottom: spacing[6],
            gap: spacing[3],
          }}
        >
          {is404Error && isExcluded ? (
            <FinancialInstitutionNotice
              ticker={normalizedTicker}
              onGoScreener={() => router.push("/(tabs)/screener" as Href)}
              onGoOverview={() => router.replace("/" as Href)}
            />
          ) : (
            <ErrorRetry
              testID="s14-error-retry"
              title={`Không thể tải Tear-Sheet ${normalizedTicker}`}
              message={profileQuery.error?.message ?? "Vui lòng thử lại."}
              onRetry={() => {
                void profileQuery.refetch();
              }}
            />
          )}
          <LegalFooter showLaws />
        </ScrollView>
      ) : !profile ? (
        <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[3] }}>
          <EmptyState
            title={`Chưa có dữ liệu hồ sơ ${normalizedTicker}`}
            actionLabel="Tải lại"
            onAction={() => {
              void profileQuery.refetch();
            }}
          />
          <LegalFooter />
        </View>
      ) : isExcluded ? (
        <ScrollView
          style={styles.flexOne}
          contentInsetAdjustmentBehavior="automatic"
          contentContainerStyle={{
            paddingHorizontal: gutter,
            paddingTop: spacing[3],
            paddingBottom: spacing[6],
            gap: spacing[3],
          }}
        >
          <FinancialInstitutionNotice
            ticker={profile.ticker}
            onGoScreener={() => router.push("/(tabs)/screener" as Href)}
            onGoOverview={() => router.replace("/" as Href)}
          />
          <LegalFooter showLaws />
        </ScrollView>
      ) : (
        <>
          <ScrollView
            testID="s14-tear-sheet-preview"
            style={[styles.flexOne, { backgroundColor: colors.surface.surfaceMuted }]}
            contentInsetAdjustmentBehavior="automatic"
            contentContainerStyle={{
              paddingHorizontal: gutter,
              paddingTop: spacing[3],
              paddingBottom: spacing[6],
              gap: spacing[3],
            }}
          >
            {showGuestOrAuthPrompt ? (
              <View
                testID="s14-xlsx-auth-cta"
                style={[
                  styles.noticeBox,
                  {
                    backgroundColor: colors.surface.surface,
                    borderColor: colors.border.strong,
                    borderRadius: radius.lg,
                    padding: spacing[3],
                    gap: spacing[2],
                  },
                ]}
              >
                <Text
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.bodyCompact.fontSize,
                    fontWeight: "600",
                  }}
                >
                  {authRequired
                    ? "Cần đăng nhập để tải bảng tính Excel (.xlsx)"
                    : "Bản PDF khả dụng ngay; bảng tính XLSX 4 sheet yêu cầu đăng nhập"}
                </Text>
                <Button
                  testID="s14-xlsx-login-btn"
                  title="Đăng nhập để tải XLSX →"
                  variant="secondary"
                  size="sm"
                  onPress={() => router.push("/(auth)/login" as Href)}
                />
              </View>
            ) : null}

            {bulkheadRetry ? (
              <View
                testID="s14-xlsx-bulkhead-notice"
                style={[
                  styles.noticeBox,
                  {
                    backgroundColor: colors.risk.midSoft,
                    borderColor: colors.risk.mid,
                    borderRadius: radius.lg,
                    padding: spacing[3],
                    gap: spacing[1],
                  },
                ]}
              >
                <Text
                  style={{
                    color: colors.risk.mid,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "600",
                  }}
                >
                  Hệ thống xuất bảng tính đang xử lý nhiều yêu cầu đồng thời (HTTP 503). Vui lòng thử lại sau giây lát.
                </Text>
              </View>
            ) : null}

            {/* Forced-Light A4 Paper Preview Surface */}
            <ThemeProvider initialPreference="light">
              <View
                testID="s14-a4-paper"
                style={[
                  styles.a4Paper,
                  {
                    backgroundColor: LIGHT_COLORS.surface.surface,
                    borderColor: LIGHT_COLORS.border.strong,
                    borderRadius: radius.lg,
                    padding: spacing[4],
                    gap: spacing[3],
                  },
                ]}
              >
                <View
                  style={[
                    styles.a4Masthead,
                    { borderBottomColor: LIGHT_COLORS.brand.primary, paddingBottom: spacing[2] },
                  ]}
                >
                  <View style={styles.flexOne}>
                    <Text
                      selectable
                      style={{
                        color: LIGHT_COLORS.ink.primary,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.screenTitle.fontSize,
                        fontWeight: "700",
                      }}
                    >
                      {`${profile.ticker} · ${cleanCompanyName}`}
                    </Text>
                    <Text
                      style={{
                        color: LIGHT_COLORS.ink.muted,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.caption.fontSize,
                        marginTop: 3,
                      }}
                    >
                      {`Hồ sơ phân tích định lượng (A4) · ${scopeLabel} · Kỳ ${periodLabel}${profile.latest_taxonomy_version ? ` · ${formatTaxonomyLabelVi(profile.latest_taxonomy_version)}` : ""}`}
                    </Text>
                  </View>
                  <RiskTierBadge tier={latestMl?.risk_tier ?? null} compact />
                </View>

                <TT99WarningBanner visible={isTt99Active} />

                {/* 4-Metric Quantitative Summary */}
                <View style={[styles.kpiStrip, { gap: spacing["1_5"] }]}>
                  {[
                    {
                      label: "1Y PD",
                      value: formatPercentVi(latestMl?.calibrated_distress_prob, { decimals: 1 }),
                    },
                    {
                      label: "Altman Z″",
                      value: formatNumberVi(latestMl?.altman_z_double_prime, 2),
                      sub: latestMl?.altman_zone
                        ? ALTMAN_ZONE_LABELS_VI[latestMl.altman_zone]
                        : undefined,
                    },
                    {
                      label: "F-Score",
                      value:
                        latestMl?.piotroski_f_score !== null &&
                        latestMl?.piotroski_f_score !== undefined
                          ? `${formatIntegerVi(latestMl.piotroski_f_score)}/9`
                          : "—",
                    },
                    {
                      label: "M-Score",
                      value: formatNumberVi(latestMl?.beneish_m8_score, 2),
                      sub: getBeneishFlagMetaVi(latestMl?.beneish_flag).label,
                    },
                  ].map((item) => (
                    <View
                      key={item.label}
                      style={[
                        styles.kpiBox,
                        {
                          backgroundColor: LIGHT_COLORS.surface.canvas,
                          borderColor: LIGHT_COLORS.border.default,
                          borderRadius: radius.md,
                          padding: spacing[2],
                        },
                      ]}
                    >
                      <Text
                        style={{
                          color: LIGHT_COLORS.ink.muted,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.caption.fontSize,
                        }}
                      >
                        {item.label}
                      </Text>
                      <Text
                        selectable
                        style={[
                          TABULAR_NUMS_STYLE,
                          {
                            color: LIGHT_COLORS.ink.primary,
                            fontFamily: typography.fontFamily.monoPrimary,
                            fontSize: typography.scale.sectionTitle.fontSize,
                            fontWeight: "700",
                            marginTop: 2,
                          },
                        ]}
                      >
                        {item.value}
                      </Text>
                      {item.sub ? (
                        <Text
                          numberOfLines={2}
                          style={{
                            color: LIGHT_COLORS.ink.subtle,
                            fontFamily: typography.fontFamily.sansPrimary,
                            fontSize: typography.scale.caption.fontSize,
                            marginTop: 2,
                          }}
                        >
                          {item.sub}
                        </Text>
                      ) : null}
                    </View>
                  ))}
                </View>

                {/* Merton DTD Snapshot */}
                <View
                  style={[
                    styles.subSection,
                    {
                      backgroundColor: LIGHT_COLORS.surface.surfaceMuted,
                      borderColor: LIGHT_COLORS.border.default,
                      borderRadius: radius.md,
                      padding: spacing["2_5"],
                      gap: 4,
                    },
                  ]}
                >
                  <Text
                    style={{
                      color: LIGHT_COLORS.brand.accentInk,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.label.fontSize,
                      fontWeight: "700",
                    }}
                  >
                    Đối chứng Thị trường · Merton DTD
                  </Text>
                  <Text
                    style={[
                      TABULAR_NUMS_STYLE,
                      {
                        color: LIGHT_COLORS.ink.primary,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.caption.fontSize,
                      },
                    ]}
                  >
                    {`DTD: ${mertonDtd !== null ? `${formatNumberVi(mertonDtd, 2)} σ` : "—"} · EDF 1 năm: ${formatPercentVi(naiveEdf, { decimals: 2 })} · P/B: ${formatMarketPbValueVi(mertonPoint?.pb_ratio, mertonPoint?.pb_flag)} · ${formatMertonDtdFlagLabelVi(mertonPoint?.dtd_flag)}`}
                  </Text>
                </View>

                {/* SHAP Waterfall Visual */}
                <View style={{ gap: spacing["1_5"] }}>
                  <Text
                    style={{
                      color: LIGHT_COLORS.brand.accentInk,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.label.fontSize,
                      fontWeight: "700",
                    }}
                  >
                    Giải trình SHAP (Log-odds)
                  </Text>
                  <ShapWaterfallSvg
                    testID="s14-shap-preview"
                    drivers={shapDrivers}
                    baseValue={shap?.base_value}
                    predictionScore={shap?.prediction_score}
                  />
                </View>

                {/* Top Ratios vs Sector */}
                {benchmarks.length > 0 ? (
                  <View style={{ gap: spacing["1_5"] }}>
                    <Text
                      style={{
                        color: LIGHT_COLORS.brand.accentInk,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.label.fontSize,
                        fontWeight: "700",
                      }}
                    >
                      Tỷ số trọng yếu vs Trung vị ngành
                    </Text>
                    {benchmarks.slice(0, 4).map((item) => (
                      <View
                        key={item.metric_name}
                        style={[
                          styles.ratioPreviewRow,
                          { borderBottomColor: LIGHT_COLORS.border.default },
                        ]}
                      >
                        <Text
                          style={{
                            color: LIGHT_COLORS.ink.primary,
                            fontFamily: typography.fontFamily.sansPrimary,
                            fontSize: typography.scale.caption.fontSize,
                            flex: 1,
                          }}
                        >
                          {sanitizeTextVi(item.display_name_vn, "Chỉ tiêu")}
                        </Text>
                        <Text
                          style={[
                            TABULAR_NUMS_STYLE,
                            {
                              color: LIGHT_COLORS.ink.primary,
                              fontFamily: typography.fontFamily.monoPrimary,
                              fontSize: typography.scale.caption.fontSize,
                              fontWeight: "700",
                            },
                          ]}
                        >
                          {formatBenchmarkCompanyValueVi(
                            item.metric_name,
                            item.company_value,
                            item.format_type,
                            activeRatioRow,
                          )}
                        </Text>
                        <Text
                          style={[
                            TABULAR_NUMS_STYLE,
                            {
                              color: LIGHT_COLORS.ink.muted,
                              fontFamily: typography.fontFamily.monoPrimary,
                              fontSize: typography.scale.caption.fontSize,
                              minWidth: 56,
                              textAlign: "right",
                            },
                          ]}
                        >
                          {`TV ${formatRatioByTypeVi(item.peer_median, item.format_type)}`}
                        </Text>
                      </View>
                    ))}
                  </View>
                ) : null}

                {/* Red Flags & Audit Footnote */}
                <View style={{ gap: 4 }}>
                  <Text
                    style={{
                      color: LIGHT_COLORS.brand.accentInk,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.label.fontSize,
                      fontWeight: "700",
                    }}
                  >
                    Cờ đỏ kế toán &amp; Kiểm chứng hồ sơ
                  </Text>
                  <Text
                    style={{
                      color: LIGHT_COLORS.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                    }}
                  >
                    {activeRedFlags.length === 0
                      ? "Không ghi nhận cảnh báo cờ đỏ kế toán trong kỳ."
                      : activeRedFlags
                          .slice(0, 3)
                          .map((rf) =>
                            `${formatRedFlagCodeLabelVi(rf.flag_code)}: ${sanitizeTextVi(rf.flag_title_vn, "Tín hiệu kế toán")}`,
                          )
                          .join(" · ")}
                  </Text>
                  <Text
                    style={{
                      color: LIGHT_COLORS.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                    }}
                  >
                    {`Hồ sơ: ${sanitizeFilingReference(latestFiling?.filing_id, periodLabel)} · ${formatAuditStatusSummaryVi(formatAuditStatusLabelVi(latestFiling?.audit_status), formatAuditOpinionLabelVi(latestFiling?.audit_opinion), latestFiling?.audit_opinion)} · Công bố ${formatDateVi(latestFiling?.published_at ?? activePeriodEnd)}`}
                  </Text>
                </View>

                <View
                  style={[
                    styles.a4Footer,
                    { borderTopColor: LIGHT_COLORS.border.strong, paddingTop: spacing[2] },
                  ]}
                >
                  <Text
                    style={{
                      color: LIGHT_COLORS.ink.subtle,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      lineHeight: typography.scale.caption.lineHeight,
                    }}
                  >
                    {`${COMPLIANCE_LAW_REFERENCES_VI.join(" · ")}. ${COMPLIANCE_DISCLAIMER_VI}`}
                  </Text>
                </View>
              </View>
            </ThemeProvider>
          </ScrollView>

          <View
            style={[
              styles.actionBar,
              {
                backgroundColor: colors.surface.surface,
                borderTopColor: colors.border.default,
                paddingHorizontal: gutter,
                paddingTop: spacing["2_5"],
                paddingBottom: Math.max(spacing[3], insets.bottom + spacing[2]),
                gap: spacing[2],
              },
            ]}
          >
            <Button
              testID="s14-export-pdf-btn"
              title="Xuất PDF (In / Chia sẻ)"
              variant="primary"
              size="md"
              loading={isExportingPdf}
              onPress={() => {
                void handleExportPdf();
              }}
              style={styles.flexOne}
            />
            <Button
              testID="s14-export-xlsx-btn"
              title="Tải bảng tính XLSX"
              variant="secondary"
              size="md"
              loading={isExportingXlsx}
              onPress={() => {
                void handleExportXlsx();
              }}
              style={styles.flexOne}
            />
          </View>
        </>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  noticeBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  a4Paper: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  a4Masthead: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: 8,
    borderBottomWidth: 2,
  },
  kpiStrip: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  kpiBox: {
    flex: 1,
    minWidth: 72,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  subSection: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  ratioPreviewRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
    paddingVertical: 4,
    borderBottomWidth: 1,
  },
  a4Footer: {
    borderTopWidth: 1,
  },
  actionBar: {
    flexDirection: "row",
    alignItems: "center",
    borderTopWidth: 1,
  },
});
