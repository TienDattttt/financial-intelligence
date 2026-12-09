import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Platform, RefreshControl, ScrollView, StyleSheet, View, useWindowDimensions } from "react-native";
import { useRouter, type Href } from "expo-router";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { ApiError } from "@/api/client";
import { sanitizeClientError } from "@/api/sanitizer";
import {
  isValidCompanyTicker,
  normalizeCompanyTicker,
  selectActiveStatementPeriod,
  useCompanyAnomalyDriversQuery,
  useCompanyBenchmarksQuery,
  useCompanyBenchmarksSummaryQuery,
  useCompanyBondSignalsQuery,
  useCompanyFilingsQuery,
  useCompanyMarketOverlayQuery,
  useCompanyProfileQuery,
  useCompanyStatementsQuery,
  useUpdateWorkspaceHandoffMutation,
  type MLScoreItem,
  type PeriodView,
  type RedFlagItem,
  type SourceDrawerRequest,
  type StatementRowItem,
  type StatementType,
} from "@/api/queries/company";
import { useIssuerSearchQuery } from "@/api/queries/meta-and-issuers";
import { FORENSIC_ANALYST_ROLES, hasAllowedRole } from "@/api/queries/forensic-agent";
import { useMetaDictionaryQuery } from "@/api/queries/private-b2b-ops";
import {
  useAddWatchlistTickerMutation,
  useCreateWatchlistMutation,
  useRemoveWatchlistTickerMutation,
  useWatchlistsQuery,
} from "@/api/queries/workspace";
import { useSession } from "@/auth/session-provider";
import {
  MAX_GUEST_WATCHLIST_ITEMS,
  addGuestWatchlistTicker,
  getGuestWatchlistTickers,
  removeGuestWatchlistTicker,
} from "@/cache/guest-watchlist-store";
import { isTt99BridgeActive, sanitizeTextVi } from "@/compliance/legal";
import {
  RATIO_LINEAGE_CATALOG_KEYS,
  formatRedFlagCodeLabelVi,
  formatRedFlagEvidenceEntriesVi,
  isCatalogRatioName,
  type CatalogRatioName,
} from "@/compliance/ratio-lineage-catalog";
import {
  ContinuityTopBar,
  EmptyState,
  ErrorRetry,
  LegalFooter,
  TT99WarningBanner,
  useToast,
  type TabOption,
} from "@/components";
import { STATEMENT_SCOPE_LABELS, useGlobalContext } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import { formatNumberVi, formatPeriodLabelVi, formatStatementMetricValueVi } from "@/utils/format-vn";
import { triggerErrorHaptic, triggerFilterToggleHaptic, triggerPrimaryActionHaptic, triggerSuccessHaptic } from "@/utils/haptics";
import { deduplicateRedFlags, isExcludedCorporateEntity, selectLatestMlScore, selectLatestRatioRow } from "./company-dossier-utils";
import { DossierLoadingSkeleton, DossierStickyHeader, FinancialInstitutionNotice } from "./dossier-header";
import { InvestigationSheet } from "@/screens/forensic/investigation-sheet";
import { SourceDrawer } from "./source-drawer";
import { FilingsTab } from "./tabs/filings-tab";
import { ModelTab } from "./tabs/model-tab";
import { OverviewTab } from "./tabs/overview-tab";
import { QualityTab } from "./tabs/quality-tab";
import { RatiosTab } from "./tabs/ratios-tab";
import { StatementsTab } from "./tabs/statements-tab";

export type CompanyDossierTab = "overview" | "statements" | "ratios" | "quality" | "model" | "filings";

export const COMPANY_DOSSIER_TABS: readonly TabOption<CompanyDossierTab>[] = [
  { key: "overview", label: "Tổng quan", testID: "s08-tab-overview" },
  { key: "statements", label: "BCTC", testID: "s08-tab-statements" },
  { key: "ratios", label: "Chỉ số", testID: "s08-tab-ratios" },
  { key: "quality", label: "Chất lượng", testID: "s08-tab-quality" },
  { key: "model", label: "Mô hình", testID: "s08-tab-model" },
  { key: "filings", label: "Tài liệu", testID: "s08-tab-filings" },
];

export function parseCompanyDossierTab(raw: string | null | undefined): CompanyDossierTab {
  if (!raw) return "overview";
  const cleaned = raw.trim().toLowerCase();
  if (cleaned === "lineage") return "filings";
  if (cleaned === "risk") return "model";
  if (
    cleaned === "overview" || cleaned === "statements" || cleaned === "ratios" ||
    cleaned === "quality" || cleaned === "model" || cleaned === "filings"
  ) {
    return cleaned;
  }
  return "overview";
}

export interface SourceDrawerContextValue {
  readonly openSourceDrawer: (request: SourceDrawerRequest) => void;
  readonly closeSourceDrawer: () => void;
  readonly activeSourceRequest: SourceDrawerRequest | null;
}

const SourceDrawerContext = createContext<SourceDrawerContextValue | null>(null);
export function useOptionalSourceDrawer(): SourceDrawerContextValue | null {
  return useContext(SourceDrawerContext);
}
export function useSourceDrawer(): SourceDrawerContextValue {
  const ctx = useContext(SourceDrawerContext);
  if (!ctx) throw new Error("useSourceDrawer must be used within CompanyDossierScreen");
  return ctx;
}

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

export interface CompanyDossierScreenProps {
  readonly ticker?: string | null;
  readonly initialTab?: string | null;
  readonly onTabParamChange?: (tab: CompanyDossierTab) => void;
}

export function CompanyDossierScreen({
  ticker: rawTickerProp,
  initialTab,
  onTabParamChange,
}: CompanyDossierScreenProps): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, spacing } = useTheme();
  const { showToast } = useToast();
  const session = useSession();
  const { scope, periodType, periodEndDate, setLastTicker } = useGlobalContext();
  const androidBottomInset = Platform.OS === "android" ? insets.bottom : 0;

  const normalizedTicker = useMemo(() => normalizeCompanyTicker(rawTickerProp), [rawTickerProp]);
  const validTicker = isValidCompanyTicker(normalizedTicker);

  const parsedInitialTab = useMemo(() => parseCompanyDossierTab(initialTab), [initialTab]);
  const [activeTab, setActiveTab] = useState<CompanyDossierTab>(parsedInitialTab);
  const prevInitialTabRef = useRef<CompanyDossierTab>(parsedInitialTab);
  useEffect(() => {
    if (prevInitialTabRef.current !== parsedInitialTab) {
      prevInitialTabRef.current = parsedInitialTab;
      setActiveTab(parsedInitialTab);
    }
  }, [parsedInitialTab]);

  const [statementType, setStatementType] = useState<StatementType>("INCOME_STATEMENT");
  const [periodsLimit, setPeriodsLimit] = useState<4 | 8>(8);
  const [growthPeriodView, setGrowthPeriodView] = useState<"TTM" | "Quarterly">("TTM");
  const [selectedBenchmarkMetric, setSelectedBenchmarkMetric] = useState<CatalogRatioName>("roe_total");
  const [showAllRatios, setShowAllRatios] = useState(false);
  const [sourceRequest, setSourceRequest] = useState<SourceDrawerRequest | null>(null);
  const [forensicSheetOpen, setForensicSheetOpen] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);

  const openSourceDrawer = useCallback((request: SourceDrawerRequest) => {
    void triggerFilterToggleHaptic();
    setSourceRequest(request);
  }, []);
  const closeSourceDrawer = useCallback(() => setSourceRequest(null), []);

  const [prevTickerForSource, setPrevTickerForSource] = useState(normalizedTicker);
  if (prevTickerForSource !== normalizedTicker) {
    setPrevTickerForSource(normalizedTicker);
    setSourceRequest(null);
    setForensicSheetOpen(false);
  }
  useEffect(() => { if (validTicker) setLastTicker(normalizedTicker); }, [normalizedTicker, setLastTicker, validTicker]);

  const handoffMutation = useUpdateWorkspaceHandoffMutation();
  const handoffMutateRef = useRef(handoffMutation.mutate);
  useEffect(() => {
    handoffMutateRef.current = handoffMutation.mutate;
  }, [handoffMutation.mutate]);
  const lastHandoffSigRef = useRef<string | null>(null);

  useEffect(() => {
    if (session.status !== "authenticated" || !validTicker) return;
    const sig = `${normalizedTicker}|${activeTab}|${scope}|${periodEndDate ?? ""}`;
    if (lastHandoffSigRef.current === sig) return;
    lastHandoffSigRef.current = sig;
    handoffMutateRef.current({
      route: `/companies/${normalizedTicker}`,
      ticker: normalizedTicker,
      tab: activeTab,
      period: periodEndDate ?? null,
      scope,
      source_device: "mobile",
    });
  }, [activeTab, normalizedTicker, periodEndDate, scope, session.status, validTicker]);

  const scrollRef = useRef<React.ComponentRef<typeof ScrollView> | null>(null);
  const handleSelectTab = useCallback(
    (nextTab: CompanyDossierTab) => {
      setActiveTab(nextTab);
      scrollRef.current?.scrollTo({ y: 0, animated: false });
      onTabParamChange?.(nextTab);
    },
    [onTabParamChange],
  );
  useEffect(() => { scrollRef.current?.scrollTo({ y: 0, animated: false }); }, [activeTab, normalizedTicker]);

  const profileQuery = useCompanyProfileQuery(normalizedTicker, { enabled: validTicker });
  const profile = profileQuery.data;
  const isExcludedEntity = useMemo(
    () => (validTicker ? isExcludedCorporateEntity(normalizedTicker, profile) : false),
    [normalizedTicker, profile, validTicker],
  );
  const canFetchCorporateData = validTicker && Boolean(profile) && !isExcludedEntity;
  const isAuthenticated = session.status === "authenticated";
  const canRunForensicAgent =
    isAuthenticated && !isExcludedEntity && hasAllowedRole(session.user?.role, FORENSIC_ANALYST_ROLES);

  const watchlistsQuery = useWatchlistsQuery({ enabled: isAuthenticated && canFetchCorporateData });
  const addWatchlistTickerMutation = useAddWatchlistTickerMutation();
  const removeWatchlistTickerMutation = useRemoveWatchlistTickerMutation();
  const createWatchlistMutation = useCreateWatchlistMutation();
  const [guestWatchlistTickers, setGuestWatchlistTickers] = useState<string[]>([]);
  const [guestWatchlistBusy, setGuestWatchlistBusy] = useState(false);

  useEffect(() => {
    if (isAuthenticated || !canFetchCorporateData) return;
    let active = true;
    void (async () => {
      try {
        const stored = await getGuestWatchlistTickers();
        if (active) setGuestWatchlistTickers(stored);
      } catch {
        // Ignore storage read failures when SQLite is unavailable in isolated tests.
      }
    })();
    return () => { active = false; };
  }, [canFetchCorporateData, isAuthenticated, normalizedTicker]);

  const cloudWatchlists = useMemo(() => watchlistsQuery.data?.watchlists ?? [], [watchlistsQuery.data?.watchlists]);
  const containingCloudWatchlist = useMemo(
    () => cloudWatchlists.find((wl) => wl.items.includes(normalizedTicker)) ?? null,
    [cloudWatchlists, normalizedTicker],
  );
  const primaryCloudWatchlist = useMemo(
    () => cloudWatchlists.find((wl) => wl.is_default) ?? cloudWatchlists[0] ?? null,
    [cloudWatchlists],
  );
  const isWatchlisted = isAuthenticated
    ? Boolean(containingCloudWatchlist)
    : guestWatchlistTickers.includes(normalizedTicker);
  const isWatchlistBusy = isAuthenticated
    ? addWatchlistTickerMutation.isPending || removeWatchlistTickerMutation.isPending || createWatchlistMutation.isPending
    : guestWatchlistBusy;

  const handleToggleWatchlist = useCallback(async () => {
    if (!validTicker || isExcludedEntity || isWatchlistBusy) return;
    if (!isAuthenticated) {
      setGuestWatchlistBusy(true);
      try {
        if (guestWatchlistTickers.includes(normalizedTicker)) {
          const updated = await removeGuestWatchlistTicker(normalizedTicker);
          setGuestWatchlistTickers(updated);
          void triggerFilterToggleHaptic();
          showToast(`Đã bỏ theo dõi ${normalizedTicker}.`, "info");
        } else {
          if (guestWatchlistTickers.length >= MAX_GUEST_WATCHLIST_ITEMS) {
            void triggerErrorHaptic();
            showToast(`Đã đạt giới hạn tối đa ${MAX_GUEST_WATCHLIST_ITEMS} mã ở chế độ Khách.`, "error");
            return;
          }
          const updated = await addGuestWatchlistTicker(normalizedTicker);
          setGuestWatchlistTickers(updated);
          void triggerSuccessHaptic();
          showToast(`Đã thêm ${normalizedTicker} vào danh sách theo dõi cục bộ.`, "success");
        }
      } catch {
        void triggerErrorHaptic();
        showToast("Không thể cập nhật danh sách theo dõi trên thiết bị.", "error");
      } finally {
        setGuestWatchlistBusy(false);
      }
      return;
    }

    try {
      if (containingCloudWatchlist) {
        await removeWatchlistTickerMutation.mutateAsync({
          watchlistId: containingCloudWatchlist.watchlist_id,
          ticker: normalizedTicker,
        });
        void triggerFilterToggleHaptic();
        showToast(`Đã bỏ theo dõi ${normalizedTicker}.`, "info");
        return;
      }
      let targetWatchlist = primaryCloudWatchlist;
      if (!targetWatchlist) {
        const refreshed = await watchlistsQuery.refetch();
        const list = refreshed.data?.watchlists ?? [];
        targetWatchlist = list.find((wl) => wl.is_default) ?? list[0] ?? null;
      }
      if (!targetWatchlist) {
        targetWatchlist = await createWatchlistMutation.mutateAsync({ name: "Danh sách theo dõi" });
      }
      await addWatchlistTickerMutation.mutateAsync({
        watchlistId: targetWatchlist.watchlist_id,
        ticker: normalizedTicker,
      });
      void triggerSuccessHaptic();
      showToast(`Đã thêm ${normalizedTicker} vào ${sanitizeTextVi(targetWatchlist.name, "Danh sách theo dõi")}.`, "success");
    } catch (err) {
      void triggerErrorHaptic();
      const message = err instanceof ApiError ? err.message : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      showToast(message, "error");
    }
  }, [
    addWatchlistTickerMutation, containingCloudWatchlist, createWatchlistMutation, guestWatchlistTickers,
    isAuthenticated, isExcludedEntity, isWatchlistBusy, normalizedTicker, primaryCloudWatchlist,
    removeWatchlistTickerMutation, showToast, validTicker, watchlistsQuery,
  ]);

  const filingsQuery = useCompanyFilingsQuery(normalizedTicker, { enabled: canFetchCorporateData });
  const issuerQuery = useIssuerSearchQuery(normalizedTicker, { enabled: canFetchCorporateData });
  const dictionaryQuery = useMetaDictionaryQuery({
    enabled: canFetchCorporateData && (activeTab === "quality" || activeTab === "filings" || activeTab === "ratios"),
  });
  const growthQuarterlyProfileQuery = useCompanyProfileQuery(normalizedTicker, {
    periodView: "Quarterly",
    enabled: canFetchCorporateData && periodType === "QUARTER" && growthPeriodView === "Quarterly" && activeTab === "overview",
  });
  const bondSignalsQuery = useCompanyBondSignalsQuery(normalizedTicker, {
    enabled: canFetchCorporateData && activeTab === "overview",
  });
  const statementsQuery = useCompanyStatementsQuery(normalizedTicker, {
    statementType,
    periodsLimit,
    enabled: canFetchCorporateData && activeTab === "statements",
  });
  const benchmarksSummaryQuery = useCompanyBenchmarksSummaryQuery(normalizedTicker, {
    periodEndDate,
    metrics: showAllRatios ? RATIO_LINEAGE_CATALOG_KEYS : null,
    enabled: canFetchCorporateData && (activeTab === "ratios" || activeTab === "filings"),
  });
  const benchmarksQuery = useCompanyBenchmarksQuery(normalizedTicker, {
    metricName: selectedBenchmarkMetric,
    periodEndDate,
    includeHistory: true,
    enabled: canFetchCorporateData && activeTab === "ratios",
  });
  const marketOverlayQuery = useCompanyMarketOverlayQuery(normalizedTicker, { enabled: canFetchCorporateData });
  const anomalyDriversQuery = useCompanyAnomalyDriversQuery(normalizedTicker, {
    topK: 5,
    enabled: canFetchCorporateData && activeTab === "model",
  });

  const issuerMeta = useMemo(
    () => (issuerQuery.data?.items ?? []).find((i) => i.ticker.toUpperCase() === normalizedTicker) ?? null,
    [issuerQuery.data?.items, normalizedTicker],
  );
  const sectorLabel = useMemo(() => {
    const parts = [issuerMeta?.icb_name_level2, issuerMeta?.icb_name_level3].filter(
      (s): s is string => typeof s === "string" && s.trim().length > 0,
    );
    return parts.length > 0 ? Array.from(new Set(parts)).join(" · ") : null;
  }, [issuerMeta?.icb_name_level2, issuerMeta?.icb_name_level3]);

  const effectiveGrowthView: PeriodView = periodType === "ANNUAL" ? "Annual" : growthPeriodView;
  const effectiveGrowthSeries =
    periodType === "QUARTER" && growthPeriodView === "Quarterly"
      ? (growthQuarterlyProfileQuery.data?.growth_series ?? profile?.growth_series ?? [])
      : (profile?.growth_series ?? []);
  const effectiveGrowthLoading =
    periodType === "QUARTER" && growthPeriodView === "Quarterly" && growthQuarterlyProfileQuery.isLoading;

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone ? spacing.semantic.gutterCompact375 : spacing.semantic.gutterStandard390;

  const filings = filingsQuery.data?.items ?? [];
  const latestFiling = filings[0] ?? null;
  const latestMl = useMemo(() => selectLatestMlScore(profile?.ml_scores, periodEndDate), [periodEndDate, profile?.ml_scores]);
  const latestRatioRow = useMemo(() => selectLatestRatioRow(profile?.ratios_table, periodEndDate), [periodEndDate, profile?.ratios_table]);

  const activeRedFlags = useMemo<readonly RedFlagItem[]>(() => {
    const flags = profile?.red_flags ?? [];
    if (flags.length === 0) return [];
    const latestFromFlags = flags.reduce<string | null>((acc, item) => {
      const d = item.period_end_date ?? null;
      if (!d) return acc;
      return !acc || d > acc ? d : acc;
    }, null);
    const targetPeriod =
      periodEndDate ??
      (typeof latestRatioRow?.period_end_date === "string"
        ? latestRatioRow.period_end_date
        : null) ??
      latestMl?.period_end_date ??
      latestFromFlags;
    if (!targetPeriod) return deduplicateRedFlags(flags);
    const filtered = flags.filter((item) => item.period_end_date === targetPeriod);
    return deduplicateRedFlags(filtered);
  }, [latestMl?.period_end_date, latestRatioRow, periodEndDate, profile?.red_flags]);

  const isTt99Active = useMemo(() => {
    const periods = [
      ...(profile?.latest_taxonomy_version ? [{ taxonomy_version: profile.latest_taxonomy_version }] : []),
      ...(profile?.growth_series ?? []),
      ...(statementsQuery.data?.periods ?? []),
    ];
    return isTt99BridgeActive(periods, statementsQuery.data?.rows ?? null, profile?.latest_quality_status ?? null);
  }, [profile, statementsQuery.data]);

  const handlePullRefresh = useCallback(async () => {
    if (!validTicker) return;
    setIsRefreshing(true);
    try {
      await Promise.all(
        canFetchCorporateData
          ? [profileQuery.refetch(), filingsQuery.refetch(), marketOverlayQuery.refetch()]
          : [profileQuery.refetch()],
      );
    } finally {
      setIsRefreshing(false);
    }
  }, [canFetchCorporateData, filingsQuery, marketOverlayQuery, profileQuery, validTicker]);

  const openModelSource = useCallback(
    (title: string, primaryLabel: string, primaryValue: string, ml: MLScoreItem) => {
      const shapDrivers = [
        ...(ml.shap_top_drivers?.top_risk_increasing ?? []),
        ...(ml.shap_top_drivers?.top_risk_decreasing ?? []),
      ].slice(0, 4);
      openSourceDrawer({
        kind: "model",
        title,
        ticker: normalizedTicker,
        provenance: {
          primaryLabel,
          primaryValue,
          statusLabel: ml.risk_tier ? `Nhóm ${ml.risk_tier}` : "Định lượng",
          statusTone: ml.risk_tier === "R4" || ml.risk_tier === "R5" ? "high" : ml.risk_tier === "R3" ? "mid" : "low",
          periodEndDate: ml.period_end_date,
          periodType: ml.period_type,
          statementScope: ml.statement_scope,
          taxonomyVersion: profile?.latest_taxonomy_version,
          filingId: ml.filing_id,
          modelVersion: ml.model_version ?? "calibrated_pd_v2",
          modelRole: ml.model_role ?? "CALIBRATED_PD_MODEL",
          explanationVi: "Đầu ra được tính trực tiếp từ hồ sơ tài chính chuẩn hóa và dữ liệu đã kiểm định theo ngày công bố thực tế.",
          evidenceItems: shapDrivers.map((d) => ({
            label: sanitizeTextVi(d.display_name_vn, "Chỉ tiêu đóng góp"),
            value: formatNumberVi(d.shap_delta, 3),
            mono: true,
          })),
        },
      });
    },
    [normalizedTicker, openSourceDrawer, profile?.latest_taxonomy_version],
  );

  const openRedFlagSource = useCallback(
    (flag: RedFlagItem) => {
      const sevUpper = flag.severity.toUpperCase();
      const tone = sevUpper === "CRITICAL" || sevUpper === "HIGH" ? "high" : sevUpper === "MEDIUM" ? "mid" : "low";
      const severityLabelVi =
        sevUpper === "CRITICAL" ? "Nghiêm trọng" : sevUpper === "HIGH" ? "Mức cao" : sevUpper === "MEDIUM" ? "Trung bình" : "Lưu ý";
      openSourceDrawer({
        kind: "red_flag",
        title: sanitizeTextVi(flag.flag_title_vn, formatRedFlagCodeLabelVi(flag.flag_code)),
        ticker: normalizedTicker,
        provenance: {
          primaryLabel: formatRedFlagCodeLabelVi(flag.flag_code),
          primaryValue: severityLabelVi,
          statusLabel: severityLabelVi,
          statusTone: tone,
          periodEndDate: flag.period_end_date,
          periodType,
          statementScope: scope,
          taxonomyVersion: profile?.latest_taxonomy_version,
          filingId: flag.filing_id ?? latestFiling?.filing_id ?? null,
          flagCode: flag.flag_code,
          severity: flag.severity,
          explanationVi: sanitizeTextVi(flag.explanation_text_vn, "Tín hiệu kiểm tra kế toán từ bộ chỉ tiêu chuẩn hóa BCTC."),
          evidenceItems: formatRedFlagEvidenceEntriesVi(flag.evidence_json),
        },
      });
    },
    [latestFiling?.filing_id, normalizedTicker, openSourceDrawer, periodType, profile?.latest_taxonomy_version, scope],
  );

  const openStatementRowSource = useCallback(
    (row: StatementRowItem) => {
      const activePeriod = selectActiveStatementPeriod(statementsQuery.data?.periods, periodEndDate);
      const val = activePeriod ? row.values[activePeriod.period_end_date] : null;
      openSourceDrawer({
        kind: "statement_row",
        title: sanitizeTextVi(row.display_name_vn, "Chỉ tiêu BCTC"),
        ticker: normalizedTicker,
        provenance: {
          primaryLabel: activePeriod?.label ?? "Kỳ gần nhất",
          primaryValue: formatStatementMetricValueVi(row.metric_id, val),
          statusLabel: row.comparable_across_taxonomy ? "Nhất quán chuẩn mực" : "Giao thời TT200 → TT99",
          statusTone: row.comparable_across_taxonomy ? "low" : "mid",
          periodEndDate: activePeriod?.period_end_date ?? null,
          periodType,
          statementScope: scope,
          taxonomyVersion: activePeriod?.taxonomy_version ?? profile?.latest_taxonomy_version,
          auditStatus: activePeriod?.audit_status ?? latestFiling?.audit_status,
          filingId: latestFiling?.filing_id ?? null,
          tt200Code: row.tt200_code,
          tt99Code: row.tt99_code,
          comparableAcrossTaxonomy: row.comparable_across_taxonomy,
          sourceProvider: latestFiling?.source_provider,
          publishedAt: latestFiling?.published_at,
        },
      });
    },
    [latestFiling, normalizedTicker, openSourceDrawer, periodEndDate, periodType, profile?.latest_taxonomy_version, scope, statementsQuery.data?.periods],
  );

  const handleOpenTearSheet = useCallback(() => {
    const targetTicker = profile?.ticker ?? normalizedTicker;
    if (!targetTicker) return;
    void triggerPrimaryActionHaptic();
    router.push(`/companies/${encodeURIComponent(targetTicker)}/tear-sheet` as Href);
  }, [normalizedTicker, profile?.ticker, router]);

  const handleOpenCompare = useCallback(() => {
    const targetTicker = profile?.ticker ?? normalizedTicker;
    if (!targetTicker) return;
    void triggerPrimaryActionHaptic();
    router.push(`/compare?tickers=${encodeURIComponent(targetTicker)}` as Href);
  }, [normalizedTicker, profile?.ticker, router]);

  const handleSelectBenchmarkMetric = useCallback((metric: string) => {
    if (isCatalogRatioName(metric)) {
      setSelectedBenchmarkMetric(metric);
    }
  }, []);

  const handleOpenPeerTicker = useCallback(
    (peer: string) => {
      const clean = normalizeCompanyTicker(peer);
      if (isValidCompanyTicker(clean)) router.push(`/companies/${encodeURIComponent(clean)}` as Href);
    },
    [router],
  );

  const sourceDrawerContextValue = useMemo<SourceDrawerContextValue>(
    () => ({ openSourceDrawer, closeSourceDrawer, activeSourceRequest: sourceRequest }),
    [closeSourceDrawer, openSourceDrawer, sourceRequest],
  );

  if (!validTicker) {
    return (
      <View testID="s08-company-screen" style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
        <ContinuityTopBar variant="push" title="Hồ sơ doanh nghiệp" />
        <View style={{ paddingHorizontal: gutter, paddingTop: spacing[4], gap: spacing[4] }}>
          <EmptyState
            testID="s08-invalid-ticker-state"
            title="Mã chứng khoán không hợp lệ"
            description="Vui lòng chọn một doanh nghiệp hợp lệ từ danh sách Sàng lọc hoặc thanh Tìm kiếm."
            actionLabel="Mở Sàng lọc DN"
            onAction={() => router.push("/(tabs)/screener" as Href)}
          />
          <LegalFooter />
        </View>
      </View>
    );
  }

  const cleanCompanyName = sanitizeTextVi(profile?.company_name_vn, normalizedTicker);
  const scopeLabel = STATEMENT_SCOPE_LABELS[scope];
  const periodLabel = formatPeriodLabelVi(latestMl?.period_end_date ?? periodEndDate, periodType);
  const is404Error =
    profileQuery.isError && profileQuery.error instanceof ApiError && profileQuery.error.status === 404;

  return (
    <SourceDrawerContext.Provider value={sourceDrawerContextValue}>
      <View testID="s08-company-screen" style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
        <ContinuityTopBar variant="push" title="Hồ sơ doanh nghiệp" />

        {profileQuery.isLoading && !profile ? (
          <DossierLoadingSkeleton gutter={gutter} />
        ) : profileQuery.isError && !profile ? (
          <ScrollView
            style={styles.flexOne}
            contentInsetAdjustmentBehavior="automatic"
            contentContainerStyle={{ paddingHorizontal: gutter, paddingTop: spacing[3], paddingBottom: spacing[6] + androidBottomInset, gap: spacing[3] }}
          >
            {is404Error && isExcludedEntity ? (
              <FinancialInstitutionNotice
                ticker={normalizedTicker}
                onGoScreener={() => router.push("/(tabs)/screener" as Href)}
                onGoOverview={() => router.replace("/" as Href)}
              />
            ) : is404Error ? (
              <EmptyState
                testID="s08-not-found-state"
                title={`Không tìm thấy hồ sơ doanh nghiệp ${normalizedTicker}`}
                description="Kiểm tra lại mã chứng khoán hoặc tìm kiếm doanh nghiệp phi tài chính trong hệ thống."
                actionLabel="Mở Sàng lọc DN"
                onAction={() => router.push("/(tabs)/screener" as Href)}
              />
            ) : (
              <ErrorRetry
                testID="s08-error-retry"
                title={`Không thể tải hồ sơ ${normalizedTicker}`}
                message={profileQuery.error?.message ?? "Vui lòng thử lại."}
                onRetry={() => { void profileQuery.refetch(); }}
              />
            )}
            <LegalFooter showLaws />
          </ScrollView>
        ) : !profile && profileQuery.fetchStatus === "paused" ? (
          <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[3] }}>
            <ErrorRetry
              testID="s08-offline-retry"
              title="Đang ngoại tuyến · Chưa có dữ liệu lưu sẵn"
              message={`Thiết bị đang mất kết nối mạng và chưa có bản lưu hồ sơ doanh nghiệp ${normalizedTicker}.`}
              onRetry={() => { void profileQuery.refetch(); }}
            />
            <LegalFooter />
          </View>
        ) : !profile ? (
          <View style={{ paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[3] }}>
            <EmptyState
              testID="s08-empty-state"
              title={`Chưa có dữ liệu hồ sơ ${normalizedTicker}`}
              actionLabel="Tải lại"
              onAction={() => { void profileQuery.refetch(); }}
            />
            <LegalFooter />
          </View>
        ) : (
          <>
            <DossierStickyHeader
              ticker={profile.ticker}
              companyName={cleanCompanyName}
              exchange={issuerMeta?.exchange ?? null}
              sectorLabel={sectorLabel}
              riskTier={latestMl?.risk_tier ?? null}
              scopeLabel={scopeLabel}
              periodLabel={periodLabel}
              taxonomyVersion={profile.latest_taxonomy_version}
              gutter={gutter}
              tabs={COMPANY_DOSSIER_TABS}
              activeTab={activeTab}
              onSelectTab={handleSelectTab}
              onPressTearSheet={handleOpenTearSheet}
              onPressCompare={!isExcludedEntity ? handleOpenCompare : undefined}
              onPressForensicAgent={canRunForensicAgent ? () => setForensicSheetOpen(true) : undefined}
              isWatchlisted={isWatchlisted}
              isWatchlistBusy={isWatchlistBusy}
              onToggleWatchlist={!isExcludedEntity ? () => { void handleToggleWatchlist(); } : undefined}
            />

            {!isExcludedEntity && activeTab === "statements" ? (
              <View style={[styles.flexOne, { paddingHorizontal: gutter, paddingTop: spacing[3], gap: spacing[2] }]}>
                {profileQuery.isError ? (
                  <ErrorRetry
                    title="Không thể làm mới hồ sơ"
                    message={profileQuery.error?.message ?? "Đang hiển thị dữ liệu đã lưu."}
                    onRetry={() => { void profileQuery.refetch(); }}
                  />
                ) : null}
                <StatementsTab
                  statementType={statementType}
                  onChangeStatementType={setStatementType}
                  scopeLabel={scopeLabel}
                  periodLabel={periodLabel}
                  preferredPeriodEndDate={periodEndDate}
                  statusFlag={profile.latest_quality_status}
                  periodsLimit={periodsLimit}
                  onChangePeriodsLimit={setPeriodsLimit}
                  data={statementsQuery.data}
                  isLoading={statementsQuery.isLoading}
                  isError={statementsQuery.isError}
                  errorMessage={statementsQuery.error?.message}
                  onRetry={() => { void statementsQuery.refetch(); }}
                  onOpenRowSource={openStatementRowSource}
                  footerComponent={
                    <View style={{ paddingTop: spacing[3], paddingBottom: spacing[6] + androidBottomInset }}>
                      <LegalFooter showLaws />
                    </View>
                  }
                />
              </View>
            ) : (
              <ScrollView
                ref={scrollRef}
                style={styles.flexOne}
                contentInsetAdjustmentBehavior="automatic"
                refreshControl={
                  <RefreshControl
                    refreshing={isRefreshing}
                    onRefresh={() => { void handlePullRefresh(); }}
                    tintColor={colors.brand.accentInk}
                  />
                }
                contentContainerStyle={{
                  paddingHorizontal: gutter,
                  paddingTop: spacing[3],
                  paddingBottom: spacing[6] + androidBottomInset,
                  gap: spacing[3],
                }}
              >
                {profileQuery.isError ? (
                  <ErrorRetry
                    title="Không thể làm mới hồ sơ"
                    message={profileQuery.error?.message ?? "Đang hiển thị dữ liệu đã lưu."}
                    onRetry={() => { void profileQuery.refetch(); }}
                  />
                ) : null}

                <TT99WarningBanner visible={isTt99Active} />

                {isExcludedEntity ? (
                  <FinancialInstitutionNotice
                    ticker={profile.ticker}
                    onGoScreener={() => router.push("/(tabs)/screener" as Href)}
                    onGoOverview={() => router.replace("/" as Href)}
                  />
                ) : activeTab === "overview" ? (
                  <OverviewTab
                    ticker={normalizedTicker}
                    periodLabel={periodLabel}
                    periodType={periodType}
                    exchange={issuerMeta?.exchange ?? null}
                    mlScores={profile.ml_scores ?? []}
                    latestMl={latestMl}
                    latestRatioRow={latestRatioRow}
                    activeRedFlags={activeRedFlags}
                    bondSignals={bondSignalsQuery.data}
                    bondSignalsLoading={bondSignalsQuery.isLoading}
                    bondSignalsError={bondSignalsQuery.isError}
                    bondSignalsErrorMessage={bondSignalsQuery.error?.message}
                    onRetryBondSignals={() => { void bondSignalsQuery.refetch(); }}
                    marketOverlay={marketOverlayQuery.data}
                    marketOverlayLoading={marketOverlayQuery.isLoading}
                    marketOverlayError={marketOverlayQuery.isError}
                    marketOverlayErrorMessage={marketOverlayQuery.error?.message}
                    onRetryMarketOverlay={() => { void marketOverlayQuery.refetch(); }}
                    growthSeries={effectiveGrowthSeries}
                    growthLoading={effectiveGrowthLoading}
                    effectiveGrowthView={effectiveGrowthView}
                    onChangeGrowthLocalView={setGrowthPeriodView}
                    capitalStructureSeries={profile.capital_structure_series ?? []}
                    latestFiling={latestFiling}
                    filingsLoading={filingsQuery.isLoading}
                    onSelectQualityTab={() => handleSelectTab("quality")}
                    onSelectFilingsTab={() => handleSelectTab("filings")}
                    onOpenTearSheet={handleOpenTearSheet}
                    onOpenSource={openSourceDrawer}
                    onOpenModelSource={openModelSource}
                    onOpenRedFlagSource={openRedFlagSource}
                  />
                ) : activeTab === "ratios" ? (
                  <RatiosTab
                    ticker={normalizedTicker}
                    data={benchmarksSummaryQuery.data}
                    dupontSeries={profile.dupont_series ?? []}
                    ratiosTable={profile.ratios_table ?? []}
                    latestRatioRow={latestRatioRow}
                    periodType={periodType}
                    periodEndDate={periodEndDate}
                    statusFlag={profile.latest_quality_status}
                    latestTaxonomyVersion={profile.latest_taxonomy_version}
                    hideTt99Banner={isTt99Active}
                    showAllRatios={showAllRatios}
                    onChangeShowAllRatios={setShowAllRatios}
                    benchmarksData={benchmarksQuery.data ?? null}
                    benchmarksLoading={benchmarksQuery.isLoading}
                    selectedBenchmarkMetric={selectedBenchmarkMetric}
                    onSelectBenchmarkMetric={handleSelectBenchmarkMetric}
                    onOpenPeerTicker={handleOpenPeerTicker}
                    isLoading={benchmarksSummaryQuery.isLoading}
                    isError={benchmarksSummaryQuery.isError}
                    errorMessage={benchmarksSummaryQuery.error?.message}
                    onRetry={() => { void benchmarksSummaryQuery.refetch(); }}
                    onOpenSource={openSourceDrawer}
                  />
                ) : activeTab === "quality" ? (
                  <QualityTab
                    ticker={normalizedTicker}
                    periodType={periodType}
                    periodEndDate={periodEndDate}
                    coreEarningsSeries={profile.core_earnings_series ?? []}
                    latestRatioRow={latestRatioRow}
                    latestMl={latestMl}
                    activeRedFlags={activeRedFlags}
                    dictionaryRedFlags={dictionaryQuery.data?.red_flags}
                    icbCodeLevel2={issuerMeta?.icb_code_level2 ?? null}
                    onOpenSource={openSourceDrawer}
                    onOpenModelSource={openModelSource}
                    onOpenRedFlagSource={openRedFlagSource}
                  />
                ) : activeTab === "model" ? (
                  <ModelTab
                    ticker={normalizedTicker}
                    periodType={periodType}
                    mlScores={profile.ml_scores ?? []}
                    latestMl={latestMl}
                    anomalyDrivers={anomalyDriversQuery.data}
                    anomalyDriversLoading={anomalyDriversQuery.isLoading}
                    anomalyDriversError={anomalyDriversQuery.isError}
                    anomalyDriversErrorMessage={anomalyDriversQuery.error?.message}
                    onRetryAnomalyDrivers={() => { void anomalyDriversQuery.refetch(); }}
                    marketOverlay={marketOverlayQuery.data}
                    marketOverlayLoading={marketOverlayQuery.isLoading}
                    marketOverlayError={marketOverlayQuery.isError}
                    marketOverlayErrorMessage={marketOverlayQuery.error?.message}
                    onRetryMarketOverlay={() => { void marketOverlayQuery.refetch(); }}
                    onOpenModelSource={openModelSource}
                    onOpenSource={openSourceDrawer}
                  />
                ) : (
                  <FilingsTab
                    ticker={normalizedTicker}
                    periodType={periodType}
                    filings={filings}
                    dictionaryRatios={dictionaryQuery.data?.ratios}
                    summaryItems={benchmarksSummaryQuery.data?.items}
                    isLoading={filingsQuery.isLoading}
                    isError={filingsQuery.isError}
                    errorMessage={filingsQuery.error?.message}
                    onRetry={() => { void filingsQuery.refetch(); }}
                    onOpenSource={openSourceDrawer}
                  />
                )}

                <LegalFooter showLaws />
              </ScrollView>
            )}
          </>
        )}

        <SourceDrawer
          ticker={normalizedTicker}
          request={sourceRequest}
          filings={filings}
          onClose={closeSourceDrawer}
        />
        <InvestigationSheet
          visible={forensicSheetOpen}
          ticker={normalizedTicker}
          onClose={() => setForensicSheetOpen(false)}
        />
      </View>
    </SourceDrawerContext.Provider>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1 },
});
