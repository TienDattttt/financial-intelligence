import React, { useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import {
  Platform,
  Pressable,
  ScrollView,
  Share,
  StyleSheet,
  Text,
  TextInput,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { ApiError } from "@/api/client";
import { useIssuerSearchQuery } from "@/api/queries/meta-and-issuers";
import {
  DEFAULT_STRESS_SHOCKS,
  STRESS_DEBOUNCE_MS,
  STRESS_PRESETS,
  STRESS_SHOCK_BOUNDS,
  buildStressIssuersCsv,
  buildStressScenarioRequest,
  buildStressShareUrl,
  clampStressUiShocks,
  isAbortError,
  isExtremeStressScenario,
  parseStressRouteParams,
  runStressTest,
  type ResolvedStressUiShocks,
  type StressPresetDef,
  type StressSectorSummaryItem,
  type StressSimulationScope,
  type StressTestResponse,
} from "@/api/queries/pro-analytics";
import { useWatchlistsQuery } from "@/api/queries/workspace";
import { sanitizeClientError } from "@/api/sanitizer";
import { useSession } from "@/auth/session-provider";
import { getGuestWatchlistTickers } from "@/cache/guest-watchlist-store";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  AlertTriangleIcon,
  Button,
  CloseIcon,
  ContinuitySheet,
  ContinuitySheetScrollView,
  ContinuityTopBar,
  EmptyState,
  ErrorRetry,
  LegalFooter,
  NumericDirectInput,
  SegmentedTabs,
  SkeletonShimmer,
  useToast,
  type ContinuitySheetRef,
  type TabOption,
} from "@/components";
import { StressImpactSvg } from "@/components/charts/stress-impact-svg";
import { STATEMENT_SCOPE_LABELS, useGlobalContext } from "@/context/global-context";
import { resolvePublicWebBaseUrl } from "@/screens/profile/profile-parts";
import { useTheme } from "@/theme/theme-context";
import { CSV_MIME_TYPE, CSV_UTI, exportTextFile } from "@/utils/export-file-io";
import { TABULAR_NUMS_STYLE, formatPeriodLabelVi } from "@/utils/format-vn";
import {
  triggerErrorHaptic,
  triggerFilterToggleHaptic,
  triggerPrimaryActionHaptic,
} from "@/utils/haptics";
import {
  Bulkhead503Banner,
  ScenarioCompareCard,
  SingleCompanyImpactCard,
  StressImpactSummaryStrip,
  StressIssuerRowCard,
  type PinnedScenarioA,
} from "./stress-test-parts";

type IssuerListTab = "top" | "newly";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };
const DEFAULT_CUSTOM_SCENARIO_NAME_VI = "Kịch bản tùy chỉnh";
const QUICK_COMPANY_TICKERS = ["HPG", "VNM", "FPT", "DGC", "MWG"] as const;
const ISSUER_PAGE_STEP = 25;

const SCOPE_TABS: readonly TabOption<StressSimulationScope>[] = [
  { key: "MARKET", label: "Toàn TT", testID: "s20-scope-market" },
  { key: "COMPANY", label: "1 DN", testID: "s20-scope-company" },
  { key: "WATCHLIST", label: "Danh mục", testID: "s20-scope-watchlist" },
];

const ISSUER_LIST_TABS: readonly TabOption<IssuerListTab>[] = [
  { key: "top", label: "Áp lực cao nhất", testID: "s20-tab-top-issuers" },
  { key: "newly", label: "Mới vượt ngưỡng", testID: "s20-tab-newly-distressed" },
];

export interface StressTestScreenProps {
  readonly initialRouteParams?: Record<string, string | string[] | undefined> | null;
}

export function StressTestScreen({
  initialRouteParams = null,
}: StressTestScreenProps = {}): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const ctx = useGlobalContext();
  const session = useSession();

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const [parsedInitialRoute] = useState(() => parseStressRouteParams(initialRouteParams));

  const [simScope, setSimScope] = useState<StressSimulationScope>(
    parsedInitialRoute.hasRouteParams ? parsedInitialRoute.scope : "MARKET",
  );
  const [companyTicker, setCompanyTicker] = useState<string>(
    parsedInitialRoute.companyTicker ?? (ctx.lastTicker || "HPG"),
  );
  const [sharedWatchlistTickers, setSharedWatchlistTickers] = useState<readonly string[] | null>(
    parsedInitialRoute.hasRouteParams &&
      parsedInitialRoute.scope === "WATCHLIST" &&
      parsedInitialRoute.watchlistTickers.length > 0
      ? parsedInitialRoute.watchlistTickers
      : null,
  );
  const [companyQuery, setCompanyQuery] = useState<string>("");
  const [debouncedCompanyQuery, setDebouncedCompanyQuery] = useState<string>("");
  const [guestTickers, setGuestTickers] = useState<string[]>([]);
  const [selectedWatchlistId, setSelectedWatchlistId] = useState<string | null>(null);

  const [shocks, setShocks] = useState<ResolvedStressUiShocks>(
    parsedInitialRoute.hasRouteParams ? parsedInitialRoute.shocks : DEFAULT_STRESS_SHOCKS,
  );
  const [scenarioName, setScenarioName] = useState<string>(
    parsedInitialRoute.hasRouteParams ? parsedInitialRoute.scenarioName : DEFAULT_CUSTOM_SCENARIO_NAME_VI,
  );
  const [showWorkingCapFx, setShowWorkingCapFx] = useState<boolean>(
    parsedInitialRoute.hasRouteParams &&
      (parsedInitialRoute.shocks.dsoShockDays !== 0 ||
        parsedInitialRoute.shocks.dioShockDays !== 0 ||
        parsedInitialRoute.shocks.fxDepreciationPct !== 0),
  );
  const [exportingCsv, setExportingCsv] = useState<boolean>(false);
  const [result, setResult] = useState<StressTestResponse | null>(null);
  const [pinnedA, setPinnedA] = useState<PinnedScenarioA | null>(null);
  const [isFetching, setIsFetching] = useState<boolean>(true);
  const [bulkhead503, setBulkhead503] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [issuerTab, setIssuerTab] = useState<IssuerListTab>("top");
  const [selectedSectorCode, setSelectedSectorCode] = useState<string | null>(null);
  const [visibleIssuerLimit, setVisibleIssuerLimit] = useState<number>(ISSUER_PAGE_STEP);

  const shocksRef = useRef<ResolvedStressUiShocks>(shocks);
  const scenarioNameRef = useRef<string>(scenarioName);
  const pinnedARef = useRef<PinnedScenarioA | null>(pinnedA);
  const debounceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const requestSeqRef = useRef<number>(0);
  const mountedRef = useRef<boolean>(true);
  const allShocksSheetRef = useRef<ContinuitySheetRef | null>(null);

  const scope = ctx.scope;
  const periodType = ctx.periodType;
  const periodEndDate = ctx.periodEndDate;

  const isAuthenticated = session.status === "authenticated";
  const watchlistsQuery = useWatchlistsQuery({
    enabled: simScope === "WATCHLIST" && isAuthenticated,
  });

  useEffect(() => {
    if (simScope !== "WATCHLIST" || isAuthenticated) return;
    let active = true;
    void getGuestWatchlistTickers()
      .then((list) => {
        if (active) setGuestTickers(list);
      })
      .catch(() => {
        if (active) setGuestTickers([]);
      });
    return () => {
      active = false;
    };
  }, [isAuthenticated, simScope]);

  useEffect(() => {
    const trimmed = companyQuery.trim();
    const timer = setTimeout(() => setDebouncedCompanyQuery(trimmed), trimmed ? 200 : 0);
    return () => clearTimeout(timer);
  }, [companyQuery]);

  const companySearchQuery = useIssuerSearchQuery(debouncedCompanyQuery, {
    enabled: simScope === "COMPANY" && debouncedCompanyQuery.length > 0,
  });

  const activeWatchlist = useMemo(() => {
    const list = watchlistsQuery.data?.watchlists ?? [];
    if (list.length === 0) return null;
    if (selectedWatchlistId) {
      const found = list.find((w) => w.watchlist_id === selectedWatchlistId);
      if (found) return found;
    }
    return list.find((w) => w.is_default) ?? list[0] ?? null;
  }, [selectedWatchlistId, watchlistsQuery.data?.watchlists]);

  const effectiveWatchlistTickers = useMemo<readonly string[]>(() => {
    if (sharedWatchlistTickers && sharedWatchlistTickers.length > 0) {
      return sharedWatchlistTickers;
    }
    return isAuthenticated ? (activeWatchlist?.items ?? []) : guestTickers;
  }, [activeWatchlist?.items, guestTickers, isAuthenticated, sharedWatchlistTickers]);

  const scopeTickersKey = useMemo(() => {
    if (simScope === "MARKET") return "__MARKET__";
    if (simScope === "COMPANY") return companyTicker ? companyTicker : "";
    return effectiveWatchlistTickers.join(",");
  }, [companyTicker, effectiveWatchlistTickers, simScope]);

  const activeScopeTickers = useMemo<string[] | null>(() => {
    if (scopeTickersKey === "__MARKET__") return null;
    if (scopeTickersKey === "") return [];
    return scopeTickersKey.split(",");
  }, [scopeTickersKey]);

  const canRunSimulation = simScope === "MARKET" || (activeScopeTickers !== null && activeScopeTickers.length > 0);

  const clearPendingDebounce = useCallback(() => {
    if (debounceTimerRef.current !== null) {
      clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
  }, []);

  const executeSimulation = useCallback(
    async (
      targetShocks: ResolvedStressUiShocks,
      targetPinnedA: PinnedScenarioA | null,
      targetName: string,
    ) => {
      if (!canRunSimulation) {
        setIsFetching(false);
        setResult(null);
        return;
      }
      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;
      const seq = requestSeqRef.current + 1;
      requestSeqRef.current = seq;
      setIsFetching(true);

      const requestBody = buildStressScenarioRequest(targetShocks, {
        scope,
        periodType,
        periodEndDate,
        scenarioName: targetPinnedA ? "Kịch bản B" : targetName,
        referenceIcrs: targetPinnedA?.response.issuer_icrs ?? null,
        tickers: simScope === "MARKET" ? null : activeScopeTickers,
        topN: 100,
      });

      try {
        const response = await runStressTest(requestBody, { signal: controller.signal });
        if (!mountedRef.current || controller.signal.aborted || seq !== requestSeqRef.current) return;
        setResult(response);
        setBulkhead503(false);
        setErrorMessage(null);
      } catch (err) {
        if (!mountedRef.current || controller.signal.aborted || isAbortError(err) || seq !== requestSeqRef.current) return;
        if (err instanceof ApiError && err.status === 503) {
          setBulkhead503(true);
          setErrorMessage(null);
        } else {
          setBulkhead503(false);
          setErrorMessage(
            err instanceof ApiError ? err.message : sanitizeClientError(err instanceof Error ? err.message : "", 0),
          );
        }
      } finally {
        if (mountedRef.current && seq === requestSeqRef.current) setIsFetching(false);
      }
    },
    [activeScopeTickers, canRunSimulation, periodEndDate, periodType, scope, simScope],
  );

  const [prevSimContextKey, setPrevSimContextKey] = useState(
    `${scope}|${periodType}|${periodEndDate ?? ""}|${simScope}|${scopeTickersKey}`,
  );
  const simContextKey = `${scope}|${periodType}|${periodEndDate ?? ""}|${simScope}|${scopeTickersKey}`;
  if (prevSimContextKey !== simContextKey) {
    setPrevSimContextKey(simContextKey);
    setSelectedSectorCode(null);
    setVisibleIssuerLimit(ISSUER_PAGE_STEP);
  }

  useEffect(() => {
    mountedRef.current = true;
    clearPendingDebounce();
    const timer = setTimeout(() => {
      void executeSimulation(shocksRef.current, pinnedARef.current, scenarioNameRef.current);
    }, 0);
    return () => {
      clearTimeout(timer);
      mountedRef.current = false;
      clearPendingDebounce();
      abortControllerRef.current?.abort();
    };
  }, [clearPendingDebounce, executeSimulation]);

  const scheduleDebouncedSimulation = useCallback(
    (nextShocks: ResolvedStressUiShocks, nextName: string) => {
      clearPendingDebounce();
      debounceTimerRef.current = setTimeout(() => {
        debounceTimerRef.current = null;
        void executeSimulation(nextShocks, pinnedARef.current, nextName);
      }, STRESS_DEBOUNCE_MS);
    },
    [clearPendingDebounce, executeSimulation],
  );

  const handleUpdateShock = useCallback(
    (key: keyof ResolvedStressUiShocks, nextVal: number) => {
      const next = clampStressUiShocks({ ...shocksRef.current, [key]: nextVal });
      shocksRef.current = next;
      scenarioNameRef.current = DEFAULT_CUSTOM_SCENARIO_NAME_VI;
      setShocks(next);
      setScenarioName(DEFAULT_CUSTOM_SCENARIO_NAME_VI);
      scheduleDebouncedSimulation(next, DEFAULT_CUSTOM_SCENARIO_NAME_VI);
    },
    [scheduleDebouncedSimulation],
  );

  const handleResetFx = useCallback(() => {
    void triggerFilterToggleHaptic();
    clearPendingDebounce();
    const next = clampStressUiShocks({ ...shocksRef.current, fxDepreciationPct: 0 });
    shocksRef.current = next;
    scenarioNameRef.current = DEFAULT_CUSTOM_SCENARIO_NAME_VI;
    setShocks(next);
    setScenarioName(DEFAULT_CUSTOM_SCENARIO_NAME_VI);
    void executeSimulation(next, pinnedARef.current, DEFAULT_CUSTOM_SCENARIO_NAME_VI);
  }, [clearPendingDebounce, executeSimulation]);

  const handleApplyPreset = useCallback(
    (preset: StressPresetDef) => {
      void triggerFilterToggleHaptic();
      clearPendingDebounce();
      const next = clampStressUiShocks(preset.shocks);
      shocksRef.current = next;
      scenarioNameRef.current = preset.scenarioName;
      setShocks(next);
      setScenarioName(preset.scenarioName);
      void executeSimulation(next, pinnedARef.current, preset.scenarioName);
    },
    [clearPendingDebounce, executeSimulation],
  );

  const handlePinScenarioA = useCallback(() => {
    if (!result) return;
    void triggerPrimaryActionHaptic();
    const snapshot: PinnedScenarioA = {
      label: scenarioNameRef.current,
      shocks: { ...shocksRef.current },
      response: result,
    };
    pinnedARef.current = snapshot;
    setPinnedA(snapshot);
    showToast("Đã ghim Kịch bản A. Chỉnh tham số để xem Kịch bản B.", "success");
  }, [result, showToast]);

  const handleUnpinScenarioA = useCallback(() => {
    void triggerFilterToggleHaptic();
    pinnedARef.current = null;
    setPinnedA(null);
    clearPendingDebounce();
    void executeSimulation(shocksRef.current, null, scenarioNameRef.current);
  }, [clearPendingDebounce, executeSimulation]);

  const handleRetrySimulation = useCallback(() => {
    clearPendingDebounce();
    void executeSimulation(shocksRef.current, pinnedARef.current, scenarioNameRef.current);
  }, [clearPendingDebounce, executeSimulation]);

  const handleShareScenarioUrl = useCallback(async () => {
    const shareUrl = buildStressShareUrl(resolvePublicWebBaseUrl(), {
      scope: simScope,
      companyTicker,
      watchlistTickers: effectiveWatchlistTickers,
      shocks: shocksRef.current,
      scenarioName: scenarioNameRef.current,
    });
    try {
      if (Platform.OS === "web" && typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(shareUrl);
        void triggerPrimaryActionHaptic();
        showToast("Đã sao chép liên kết kịch bản Stress-Test.", "success");
        return;
      }
      await Share.share({
        title: "Kịch bản Stress-Test FinIntel",
        message: shareUrl,
        url: shareUrl,
      });
      void triggerPrimaryActionHaptic();
    } catch {
      void triggerErrorHaptic();
      showToast("Không thể chia sẻ liên kết kịch bản.", "error");
    }
  }, [companyTicker, effectiveWatchlistTickers, showToast, simScope]);

  const handleExportIssuersCsv = useCallback(async (itemsToExport: readonly StressTestResponse["top_stressed_issuers"][number][]) => {
    if (exportingCsv || itemsToExport.length === 0) return;
    setExportingCsv(true);
    try {
      const csvContent = buildStressIssuersCsv(itemsToExport);
      await exportTextFile({
        content: csvContent,
        filename: "finintel-stress-test.csv",
        mimeType: CSV_MIME_TYPE,
        uti: CSV_UTI,
        dialogTitle: "Xuất kết quả Stress-Test (CSV)",
      });
      void triggerPrimaryActionHaptic();
      showToast("Đã xuất bảng kết quả Stress-Test (CSV).", "success");
    } catch {
      void triggerErrorHaptic();
      showToast("Không thể xuất tệp CSV kết quả mô phỏng.", "error");
    } finally {
      setExportingCsv(false);
    }
  }, [exportingCsv, showToast]);

  const pinnedSectorMap = useMemo<ReadonlyMap<string, StressSectorSummaryItem> | undefined>(() => {
    if (!pinnedA) return undefined;
    return new Map(pinnedA.response.sector_summary.map((s) => [s.icb_code_level2, s]));
  }, [pinnedA]);

  const singleCompanyRow = useMemo(() => {
    if (simScope !== "COMPANY" || !result) return null;
    return result.newly_distressed_issuers[0] ?? result.top_stressed_issuers[0] ?? null;
  }, [result, simScope]);

  const selectedSectorName = useMemo(() => {
    if (!selectedSectorCode || !result) return null;
    const found = result.sector_summary.find((s) => s.icb_code_level2 === selectedSectorCode);
    return found ? sanitizeTextVi(found.icb_name_level2, selectedSectorCode) : selectedSectorCode;
  }, [result, selectedSectorCode]);

  const displayedIssuers = useMemo(() => {
    if (!result) return [];
    const base = issuerTab === "newly" ? result.newly_distressed_issuers : result.top_stressed_issuers;
    if (!selectedSectorCode) return base;
    return base.filter((it) => it.icb_code_level2 === selectedSectorCode);
  }, [issuerTab, result, selectedSectorCode]);

  const isExtreme = isExtremeStressScenario(shocks);
  const wcFxActiveBadges = [
    shocks.dsoShockDays !== 0 ? `DSO ${shocks.dsoShockDays > 0 ? "+" : ""}${shocks.dsoShockDays}n` : null,
    shocks.dioShockDays !== 0 ? `DIO ${shocks.dioShockDays > 0 ? "+" : ""}${shocks.dioShockDays}n` : null,
    shocks.fxDepreciationPct !== 0 ? `FX ${shocks.fxDepreciationPct > 0 ? "+" : ""}${shocks.fxDepreciationPct}%` : null,
  ].filter((x): x is string => Boolean(x));

  const periodSubtitle = `${STATEMENT_SCOPE_LABELS[scope]} · ${formatPeriodLabelVi(periodEndDate, periodType)}`;
  const captionSize = typography.scale.caption.fontSize;

  return (
    <View testID="s20-stress-test-screen" style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar variant="push" title="Stress-Test Vĩ mô" subtitle={`IMF WP/15/216 · ${periodSubtitle}`} />

      <ScrollView
        style={styles.flexOne}
        contentInsetAdjustmentBehavior="automatic"
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{
          paddingHorizontal: gutter,
          paddingTop: spacing[3],
          paddingBottom: spacing[6] + (Platform.OS === "android" ? insets.bottom : 0),
          gap: spacing[3],
        }}
      >
        <View style={{ gap: spacing[2] }}>
          <SegmentedTabs
            testID="s20-scope-tabs"
            options={SCOPE_TABS}
            value={simScope}
            onChange={(nextScope) => {
              if (nextScope !== "WATCHLIST") {
                setSharedWatchlistTickers(null);
              }
              setSimScope(nextScope);
            }}
          />

          <View style={[styles.shareExportRow, { gap: spacing[2] }]}>
            <Pressable
              testID="s20-share-url-btn"
              onPress={() => {
                void handleShareScenarioUrl();
              }}
              accessibilityRole="button"
              accessibilityLabel="Chia sẻ liên kết kịch bản Stress-Test đồng bộ Web và Mobile"
              style={({ pressed }) => [
                styles.presetChip,
                styles.flexOne,
                {
                  backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
                  borderColor: colors.border.strong,
                  borderRadius: radius.pill,
                  paddingHorizontal: spacing[3],
                },
              ]}
            >
              <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700" }}>
                Chia sẻ kịch bản
              </Text>
            </Pressable>
            <Pressable
              testID="s20-export-csv-btn"
              disabled={exportingCsv || displayedIssuers.length === 0}
              onPress={() => {
                void handleExportIssuersCsv(displayedIssuers);
              }}
              accessibilityRole="button"
              accessibilityLabel="Xuất danh sách doanh nghiệp chịu cú sốc ra tệp CSV"
              style={({ pressed }) => [
                styles.presetChip,
                styles.flexOne,
                {
                  backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
                  borderColor: colors.border.strong,
                  borderRadius: radius.pill,
                  paddingHorizontal: spacing[3],
                  opacity: displayedIssuers.length === 0 ? 0.5 : 1,
                },
              ]}
            >
              <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700" }}>
                {exportingCsv ? "Đang xuất CSV…" : "Xuất CSV"}
              </Text>
            </Pressable>
          </View>

          {simScope === "COMPANY" ? (
            <View style={[styles.card, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing["2_5"], gap: spacing[2] }]}>
              <TextInput
                testID="s20-company-search-input"
                value={companyQuery}
                onChangeText={setCompanyQuery}
                placeholder={`Đang chọn ${companyTicker} — tìm mã khác (VD: VNM, FPT)`}
                placeholderTextColor={colors.ink.subtle}
                autoCapitalize="characters"
                autoCorrect={false}
                accessibilityLabel="Tìm doanh nghiệp để chạy stress-test đơn lẻ"
                style={[styles.searchInput, TABULAR_NUMS_STYLE, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.strong, borderRadius: radius.md, color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.bodyCompact.fontSize, paddingHorizontal: spacing[3] }]}
              />
              <ScrollView horizontal keyboardShouldPersistTaps="handled" showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: spacing["1_5"] }}>
                {(companyQuery.trim() ? (companySearchQuery.data?.items ?? []).map((i) => i.ticker) : QUICK_COMPANY_TICKERS).map((t) => {
                  const selected = t === companyTicker;
                  return (
                    <Pressable
                      key={t}
                      testID={`s20-company-pick-${t}`}
                      onPress={() => {
                        void triggerFilterToggleHaptic();
                        setCompanyTicker(t);
                        setCompanyQuery("");
                      }}
                      accessibilityRole="button"
                      accessibilityLabel={`Chọn doanh nghiệp ${t} để mô phỏng`}
                      accessibilityState={{ selected }}
                      style={[styles.presetChip, { backgroundColor: selected ? colors.brand.accentSoft : colors.surface.surfaceMuted, borderColor: selected ? colors.brand.accentInk : colors.border.default, borderRadius: radius.pill, paddingHorizontal: spacing["2_5"] }]}
                    >
                      <Text style={[TABULAR_NUMS_STYLE, { color: selected ? colors.brand.accentInk : colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" }]}>
                        {t}
                      </Text>
                    </Pressable>
                  );
                })}
              </ScrollView>
            </View>
          ) : null}

          {simScope === "WATCHLIST" ? (
            <View style={[styles.card, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing["2_5"], gap: spacing["1_5"] }]}>
              <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700" }}>
                {activeScopeTickers && activeScopeTickers.length > 0
                  ? `Danh mục đang mô phỏng (${activeScopeTickers.length} mã): ${activeScopeTickers.slice(0, 8).join(", ")}${activeScopeTickers.length > 8 ? "…" : ""}`
                  : "Danh mục theo dõi hiện chưa có mã doanh nghiệp nào"}
              </Text>
              {(watchlistsQuery.data?.watchlists.length ?? 0) > 1 ? (
                <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: spacing["1_5"] }}>
                  {watchlistsQuery.data?.watchlists.map((wl) => {
                    const active = wl.watchlist_id === activeWatchlist?.watchlist_id;
                    return (
                      <Pressable
                        key={wl.watchlist_id}
                        onPress={() => {
                          setSharedWatchlistTickers(null);
                          setSelectedWatchlistId(wl.watchlist_id);
                        }}
                        accessibilityRole="tab"
                        accessibilityLabel={`Chọn danh mục ${wl.name}`}
                        accessibilityState={{ selected: active }}
                        style={[styles.presetChip, { backgroundColor: active ? colors.brand.accentSoft : colors.surface.surfaceMuted, borderColor: active ? colors.brand.accentInk : colors.border.default, borderRadius: radius.pill, paddingHorizontal: spacing["2_5"] }]}
                      >
                        <Text style={{ color: active ? colors.brand.accentInk : colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "600" }}>
                          {`${wl.name} (${wl.items.length})`}
                        </Text>
                      </Pressable>
                    );
                  })}
                </ScrollView>
              ) : null}
            </View>
          ) : null}

          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: spacing["1_5"] }}>
            {STRESS_PRESETS.map((preset) => {
              const isSelected =
                shocks.revenuePct === preset.shocks.revenuePct &&
                shocks.grossMarginPp === preset.shocks.grossMarginPp &&
                shocks.interestRateBps === preset.shocks.interestRateBps &&
                shocks.fxDepreciationPct === preset.shocks.fxDepreciationPct &&
                shocks.dsoShockDays === preset.shocks.dsoShockDays &&
                shocks.dioShockDays === preset.shocks.dioShockDays;
              return (
                <Pressable
                  key={preset.id}
                  testID={`s20-preset-${preset.id}`}
                  onPress={() => handleApplyPreset(preset)}
                  accessibilityRole="button"
                  accessibilityLabel={`Áp dụng kịch bản ${preset.label}`}
                  accessibilityState={{ selected: isSelected }}
                  style={[
                    styles.presetChip,
                    {
                      backgroundColor: isSelected ? colors.brand.accentSoft : colors.surface.surface,
                      borderColor: isSelected ? colors.brand.accentInk : colors.border.default,
                      borderRadius: radius.pill,
                      paddingHorizontal: spacing[3],
                      paddingVertical: spacing["1_5"],
                    },
                  ]}
                >
                  <Text style={{ color: isSelected ? colors.brand.accentInk : colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: isSelected ? "700" : "600" }}>
                    {preset.label}
                  </Text>
                </Pressable>
              );
            })}
          </ScrollView>
        </View>

        {!canRunSimulation ? (
          <EmptyState
            testID="s20-scope-empty"
            title="Chưa có mã doanh nghiệp để mô phỏng"
            description="Thêm doanh nghiệp vào Danh mục theo dõi để chạy mô phỏng stress-test riêng cho danh mục của bạn."
            actionLabel="Mở Danh mục theo dõi"
            onAction={() => router.push("/(tabs)/watchlist" as Href)}
          />
        ) : !result && isFetching ? (
          <View testID="s20-loading-skeleton" style={{ gap: spacing[3] }}>
            <SkeletonShimmer height={132} />
            <SkeletonShimmer height={210} />
          </View>
        ) : result ? (
          <>
            <StressImpactSummaryStrip
              result={result}
              isFetching={isFetching}
              simScope={simScope}
              companyTicker={companyTicker}
              pinnedA={pinnedA}
              onPinA={handlePinScenarioA}
              onUnpinA={handleUnpinScenarioA}
            />

            {simScope === "COMPANY" && singleCompanyRow ? (
              <SingleCompanyImpactCard
                item={singleCompanyRow}
                onOpenCompany={(t) => router.push(`/companies/${encodeURIComponent(t)}` as Href)}
              />
            ) : null}
          </>
        ) : null}

        <View style={[styles.card, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing[3], gap: spacing[2] }]}>
          <View style={[styles.sectionHeader, { gap: spacing[2] }]}>
            <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700", flex: 1 }}>
              Tham số cú sốc vĩ mô
            </Text>
            <Pressable
              testID="s20-open-all-shocks-btn"
              onPress={() => {
                void triggerFilterToggleHaptic();
                allShocksSheetRef.current?.present();
              }}
              accessibilityRole="button"
              accessibilityLabel="Mở bảng chỉnh chi tiết 6 cú sốc vĩ mô"
              style={({ pressed }) => [
                styles.sheetBtn,
                { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.pill, paddingHorizontal: spacing["2_5"] },
              ]}
            >
              <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700" }}>
                Chỉnh 6 cú sốc
              </Text>
            </Pressable>
          </View>

          {isExtreme ? (
            <View testID="s20-extreme-warning-banner" accessibilityRole="alert" style={[styles.warnBox, { backgroundColor: colors.risk.highSoft, borderColor: colors.risk.high, borderRadius: radius.md, padding: spacing[2], gap: spacing[2] }]}>
              <AlertTriangleIcon size={16} color={colors.risk.high} />
              <Text style={{ color: colors.risk.high, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "600", flex: 1 }}>
                Kịch bản cực đoan (DT ≤ −40%, lãi suất ≥ +600 bps hoặc DSO ≥ +90 ngày) — kết quả phản ánh áp lực đuôi nghiêm trọng.
              </Text>
            </View>
          ) : null}

          <NumericDirectInput
            testID="s20-shock-revenue"
            label="Cú sốc doanh thu"
            value={shocks.revenuePct}
            min={STRESS_SHOCK_BOUNDS.revenuePct.uiMin}
            max={STRESS_SHOCK_BOUNDS.revenuePct.uiMax}
            step={STRESS_SHOCK_BOUNDS.revenuePct.step}
            unit={STRESS_SHOCK_BOUNDS.revenuePct.unit}
            helperText="Phạm vi hợp lệ: -80% đến +50%."
            onChangeValue={(v) => handleUpdateShock("revenuePct", v)}
          />

          <NumericDirectInput
            testID="s20-shock-margin"
            label="Cú sốc biên lợi nhuận gộp"
            value={shocks.grossMarginPp}
            min={STRESS_SHOCK_BOUNDS.grossMarginPp.uiMin}
            max={STRESS_SHOCK_BOUNDS.grossMarginPp.uiMax}
            step={STRESS_SHOCK_BOUNDS.grossMarginPp.step}
            unit={STRESS_SHOCK_BOUNDS.grossMarginPp.unit}
            onChangeValue={(v) => handleUpdateShock("grossMarginPp", v)}
          />

          <NumericDirectInput
            testID="s20-shock-rate"
            label="Cú sốc lãi suất vay"
            value={shocks.interestRateBps}
            min={STRESS_SHOCK_BOUNDS.interestRateBps.uiMin}
            max={STRESS_SHOCK_BOUNDS.interestRateBps.uiMax}
            step={STRESS_SHOCK_BOUNDS.interestRateBps.step}
            unit={STRESS_SHOCK_BOUNDS.interestRateBps.unit}
            onChangeValue={(v) => handleUpdateShock("interestRateBps", v)}
          />

          <Pressable
            testID="s20-toggle-wc-fx-btn"
            onPress={() => {
              void triggerFilterToggleHaptic();
              setShowWorkingCapFx((prev) => !prev);
            }}
            accessibilityRole="button"
            accessibilityLabel={showWorkingCapFx ? "Thu gọn cú sốc vốn lưu động và tỷ giá FX" : "Mở rộng cú sốc vốn lưu động DSO DIO và tỷ giá FX"}
            accessibilityState={{ expanded: showWorkingCapFx }}
            style={({ pressed }) => [
              styles.expandBtn,
              { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, paddingHorizontal: spacing[3], paddingVertical: spacing[2] },
            ]}
          >
            <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700", flex: 1 }}>
              {showWorkingCapFx ? "Thu gọn vốn lưu động (DSO/DIO) & FX" : "Mở rộng vốn lưu động (DSO/DIO) & FX"}
            </Text>
            {wcFxActiveBadges.length > 0 ? (
              <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "600" }]}>
                {wcFxActiveBadges.join(" · ")}
              </Text>
            ) : null}
          </Pressable>

          {showWorkingCapFx ? (
            <View style={{ gap: spacing[2] }}>
              <NumericDirectInput
                testID="s20-shock-dso"
                label="Kéo dài phải thu (DSO)"
                value={shocks.dsoShockDays}
                min={STRESS_SHOCK_BOUNDS.dsoShockDays.uiMin}
                max={STRESS_SHOCK_BOUNDS.dsoShockDays.uiMax}
                step={STRESS_SHOCK_BOUNDS.dsoShockDays.step}
                unit={STRESS_SHOCK_BOUNDS.dsoShockDays.unit}
                onChangeValue={(v) => handleUpdateShock("dsoShockDays", v)}
              />
              <NumericDirectInput
                testID="s20-shock-dio"
                label="Kéo dài tồn kho (DIO)"
                value={shocks.dioShockDays}
                min={STRESS_SHOCK_BOUNDS.dioShockDays.uiMin}
                max={STRESS_SHOCK_BOUNDS.dioShockDays.uiMax}
                step={STRESS_SHOCK_BOUNDS.dioShockDays.step}
                unit={STRESS_SHOCK_BOUNDS.dioShockDays.unit}
                onChangeValue={(v) => handleUpdateShock("dioShockDays", v)}
              />
              <NumericDirectInput
                testID="s20-shock-fx"
                label="Giảm giá VND / USD"
                value={shocks.fxDepreciationPct}
                min={STRESS_SHOCK_BOUNDS.fxDepreciationPct.uiMin}
                max={STRESS_SHOCK_BOUNDS.fxDepreciationPct.uiMax}
                step={STRESS_SHOCK_BOUNDS.fxDepreciationPct.step}
                unit={STRESS_SHOCK_BOUNDS.fxDepreciationPct.unit}
                onChangeValue={(v) => handleUpdateShock("fxDepreciationPct", v)}
              />
            </View>
          ) : null}

          {shocks.fxDepreciationPct !== 0 && result && result.fx_disclosed_issuers_count === 0 ? (
            <View testID="s20-fx-undisclosed-banner" style={[styles.card, { backgroundColor: colors.risk.midSoft, borderColor: colors.risk.mid, borderRadius: radius.md, padding: spacing["2_5"], gap: spacing[2] }]}>
              <View>
                <Text style={{ color: colors.risk.mid, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }}>
                  Chưa có doanh nghiệp công bố dư nợ ngoại tệ (PIT)
                </Text>
                <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, lineHeight: typography.scale.caption.lineHeight, marginTop: 2 }}>
                  Không có doanh nghiệp nào trong kỳ hiện tại công bố dư nợ ngoại tệ ròng, nên cú sốc tỷ giá khác 0% giữ các chỉ số nợ phụ thuộc ngoại tệ ở mức 0 / N/A.
                </Text>
              </View>
              <Button testID="s20-reset-fx-btn" title="Đặt FX về 0%" variant="secondary" size="sm" onPress={handleResetFx} />
            </View>
          ) : null}
        </View>

        {bulkhead503 ? <Bulkhead503Banner onRetry={handleRetrySimulation} retrying={isFetching} /> : null}
        {errorMessage ? (
          <ErrorRetry testID="s20-error-banner" title="Không thể hoàn tất mô phỏng" message={errorMessage} onRetry={handleRetrySimulation} />
        ) : null}

        {result ? (
          <>
            {pinnedA ? (
              <ScenarioCompareCard
                pinnedA={pinnedA}
                currentB={result}
                currentShocks={shocks}
                selectedSectorCode={selectedSectorCode}
                onUpdateA={handlePinScenarioA}
                onUnpin={handleUnpinScenarioA}
                onPressTicker={(t) => router.push(`/companies/${encodeURIComponent(t)}` as Href)}
              />
            ) : null}

            {simScope !== "COMPANY" ? (
              <View style={[styles.card, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing[3], gap: spacing[2] }]}>
                <View style={[styles.sectionHeader, { gap: spacing[2] }]}>
                  <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700", flex: 1 }}>
                    Nợ rủi ro theo ngành (chạm để lọc)
                  </Text>
                  {selectedSectorName ? (
                    <Pressable
                      testID="s20-clear-sector-filter"
                      onPress={() => {
                        void triggerFilterToggleHaptic();
                        setSelectedSectorCode(null);
                      }}
                      accessibilityRole="button"
                      accessibilityLabel={`Bỏ lọc ngành ${selectedSectorName}`}
                      style={[styles.filterChip, { backgroundColor: colors.brand.accentSoft, borderColor: colors.brand.accentInk, borderRadius: radius.pill, paddingHorizontal: spacing[2], gap: 4 }]}
                    >
                      <Text numberOfLines={1} style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700", maxWidth: 130 }}>
                        {`Ngành: ${selectedSectorName}`}
                      </Text>
                      <CloseIcon size={12} color={colors.brand.accentInk} />
                    </Pressable>
                  ) : null}
                </View>
                <StressImpactSvg
                  testID="s20-stress-impact"
                  sectors={result.sector_summary}
                  pinnedSectorMap={pinnedSectorMap}
                  selectedSectorCode={selectedSectorCode}
                  onSelectSector={(code) => {
                    setSelectedSectorCode(code);
                    setVisibleIssuerLimit(ISSUER_PAGE_STEP);
                  }}
                  maxSectors={8}
                />
              </View>
            ) : null}

            <View style={{ gap: spacing[2] }}>
              <SegmentedTabs
                testID="s20-issuer-list-tabs"
                options={ISSUER_LIST_TABS}
                value={issuerTab}
                onChange={(next) => {
                  setIssuerTab(next);
                  setVisibleIssuerLimit(ISSUER_PAGE_STEP);
                }}
              />

              {displayedIssuers.length === 0 ? (
                <EmptyState
                  testID="s20-issuers-empty"
                  title={
                    issuerTab === "newly"
                      ? "Không có doanh nghiệp mới vượt ngưỡng ICR < 1"
                      : "Không có doanh nghiệp chịu áp lực nổi bật"
                  }
                  description={
                    selectedSectorName
                      ? `Không có doanh nghiệp phù hợp trong ngành ${selectedSectorName}. Chạm thẻ ngành ở trên để bỏ lọc.`
                      : "Thử tăng mức cú sốc doanh thu hoặc lãi suất để quan sát độ nhạy."
                  }
                />
              ) : (
                <View style={[styles.card, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, overflow: "hidden" }]}>
                  {displayedIssuers.slice(0, visibleIssuerLimit).map((item, idx, arr) => (
                    <StressIssuerRowCard
                      key={item.issuer_id || item.ticker}
                      item={item}
                      pinnedScenarioA={pinnedA}
                      isLast={idx === arr.length - 1}
                      onPressTicker={(t) => router.push(`/companies/${encodeURIComponent(t)}` as Href)}
                    />
                  ))}
                  {displayedIssuers.length > visibleIssuerLimit ? (
                    <Pressable
                      testID="s20-load-more-issuers"
                      onPress={() => {
                        void triggerFilterToggleHaptic();
                        setVisibleIssuerLimit((prev) => prev + ISSUER_PAGE_STEP);
                      }}
                      accessibilityRole="button"
                      accessibilityLabel={`Xem thêm doanh nghiệp (đang hiện ${visibleIssuerLimit} trên ${displayedIssuers.length})`}
                      style={({ pressed }) => [
                        styles.loadMoreBtn,
                        { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted, borderTopColor: colors.border.default },
                      ]}
                    >
                      <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700" }}>
                        {`Xem thêm (${Math.min(visibleIssuerLimit, displayedIssuers.length)}/${displayedIssuers.length} DN)`}
                      </Text>
                    </Pressable>
                  ) : null}
                </View>
              )}
            </View>
          </>
        ) : null}

        <LegalFooter showLaws />
      </ScrollView>

      <ContinuitySheet
        testID="s20-all-shocks-sheet"
        sheetRef={allShocksSheetRef}
        title="Chỉnh chi tiết 6 cú sốc vĩ mô"
        subtitle="Doanh thu, Biên gộp, Lãi suất, DSO, DIO & Tỷ giá FX"
        snapPoints={["70%", "92%"]}
        initialSnapIndex={0}
      >
        <ContinuitySheetScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ padding: spacing[4], gap: spacing[2] }}>
          <NumericDirectInput testID="s20-sheet-revenue" label="Cú sốc doanh thu" value={shocks.revenuePct} min={STRESS_SHOCK_BOUNDS.revenuePct.uiMin} max={STRESS_SHOCK_BOUNDS.revenuePct.uiMax} step={STRESS_SHOCK_BOUNDS.revenuePct.step} unit={STRESS_SHOCK_BOUNDS.revenuePct.unit} onChangeValue={(v) => handleUpdateShock("revenuePct", v)} />
          <NumericDirectInput testID="s20-sheet-margin" label="Cú sốc biên lợi nhuận gộp" value={shocks.grossMarginPp} min={STRESS_SHOCK_BOUNDS.grossMarginPp.uiMin} max={STRESS_SHOCK_BOUNDS.grossMarginPp.uiMax} step={STRESS_SHOCK_BOUNDS.grossMarginPp.step} unit={STRESS_SHOCK_BOUNDS.grossMarginPp.unit} onChangeValue={(v) => handleUpdateShock("grossMarginPp", v)} />
          <NumericDirectInput testID="s20-sheet-rate" label="Cú sốc lãi suất vay" value={shocks.interestRateBps} min={STRESS_SHOCK_BOUNDS.interestRateBps.uiMin} max={STRESS_SHOCK_BOUNDS.interestRateBps.uiMax} step={STRESS_SHOCK_BOUNDS.interestRateBps.step} unit={STRESS_SHOCK_BOUNDS.interestRateBps.unit} onChangeValue={(v) => handleUpdateShock("interestRateBps", v)} />
          <NumericDirectInput testID="s20-sheet-dso" label="Kéo dài phải thu (DSO)" value={shocks.dsoShockDays} min={STRESS_SHOCK_BOUNDS.dsoShockDays.uiMin} max={STRESS_SHOCK_BOUNDS.dsoShockDays.uiMax} step={STRESS_SHOCK_BOUNDS.dsoShockDays.step} unit={STRESS_SHOCK_BOUNDS.dsoShockDays.unit} onChangeValue={(v) => handleUpdateShock("dsoShockDays", v)} />
          <NumericDirectInput testID="s20-sheet-dio" label="Kéo dài tồn kho (DIO)" value={shocks.dioShockDays} min={STRESS_SHOCK_BOUNDS.dioShockDays.uiMin} max={STRESS_SHOCK_BOUNDS.dioShockDays.uiMax} step={STRESS_SHOCK_BOUNDS.dioShockDays.step} unit={STRESS_SHOCK_BOUNDS.dioShockDays.unit} onChangeValue={(v) => handleUpdateShock("dioShockDays", v)} />
          <NumericDirectInput testID="s20-sheet-fx" label="Giảm giá VND / USD" value={shocks.fxDepreciationPct} min={STRESS_SHOCK_BOUNDS.fxDepreciationPct.uiMin} max={STRESS_SHOCK_BOUNDS.fxDepreciationPct.uiMax} step={STRESS_SHOCK_BOUNDS.fxDepreciationPct.step} unit={STRESS_SHOCK_BOUNDS.fxDepreciationPct.unit} onChangeValue={(v) => handleUpdateShock("fxDepreciationPct", v)} />
        </ContinuitySheetScrollView>
      </ContinuitySheet>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1 },
  shareExportRow: { flexDirection: "row", alignItems: "center" },
  card: { borderWidth: 1, borderCurve: "continuous" },
  sectionHeader: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  searchInput: { minHeight: 38, borderWidth: 1, borderCurve: "continuous" },
  presetChip: { minHeight: 32, borderWidth: 1, borderCurve: "continuous", alignItems: "center", justifyContent: "center" },
  sheetBtn: { minHeight: 28, borderWidth: 1, alignItems: "center", justifyContent: "center" },
  warnBox: { flexDirection: "row", alignItems: "flex-start", borderWidth: 1, borderCurve: "continuous" },
  expandBtn: { flexDirection: "row", alignItems: "center", borderWidth: 1, borderCurve: "continuous", minHeight: 38 },
  filterChip: { flexDirection: "row", alignItems: "center", minHeight: 26, borderWidth: 1 },
  loadMoreBtn: { minHeight: 40, borderTopWidth: StyleSheet.hairlineWidth, alignItems: "center", justifyContent: "center" },
});
