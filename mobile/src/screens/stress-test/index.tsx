import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";

import { ApiError } from "@/api/client";
import {
  DEFAULT_STRESS_SHOCKS,
  STRESS_DEBOUNCE_MS,
  STRESS_PRESETS,
  STRESS_SHOCK_BOUNDS,
  buildStressScenarioRequest,
  clampStressUiShocks,
  isAbortError,
  runStressTest,
  type StressPresetDef,
  type StressSectorSummaryItem,
  type StressTestResponse,
  type StressUiShocks,
} from "@/api/queries/pro-analytics";
import {
  Button,
  ContinuityTopBar,
  EmptyState,
  ErrorRetry,
  LegalFooter,
  NumericDirectInput,
  SegmentedTabs,
  SkeletonShimmer,
  useToast,
  type TabOption,
} from "@/components";
import { StressImpactSvg } from "@/components/charts/stress-impact-svg";
import { STATEMENT_SCOPE_LABELS, useGlobalContext } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import { formatPeriodLabelVi } from "@/utils/format-vn";
import { triggerFilterToggleHaptic, triggerPrimaryActionHaptic } from "@/utils/haptics";
import {
  Bulkhead503Banner,
  ScenarioCompareCard,
  StressIssuerRowCard,
  StressMarketSummaryCard,
  type PinnedScenarioA,
} from "./stress-test-parts";

type IssuerListTab = "top" | "newly";

const ISSUER_LIST_TABS: readonly TabOption<IssuerListTab>[] = [
  { key: "top", label: "Áp lực cao nhất", testID: "s20-tab-top-issuers" },
  { key: "newly", label: "Mới vượt ngưỡng", testID: "s20-tab-newly-distressed" },
];

export function StressTestScreen(): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const { colors, platform, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const ctx = useGlobalContext();

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const [shocks, setShocks] = useState<StressUiShocks>(DEFAULT_STRESS_SHOCKS);
  const [scenarioName, setScenarioName] = useState<string>("Custom Stress");
  const [result, setResult] = useState<StressTestResponse | null>(null);
  const [pinnedA, setPinnedA] = useState<PinnedScenarioA | null>(null);
  const [isFetching, setIsFetching] = useState<boolean>(true);
  const [bulkhead503, setBulkhead503] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [issuerTab, setIssuerTab] = useState<IssuerListTab>("top");

  const shocksRef = useRef<StressUiShocks>(shocks);
  const scenarioNameRef = useRef<string>(scenarioName);
  const pinnedARef = useRef<PinnedScenarioA | null>(pinnedA);
  const debounceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const requestSeqRef = useRef<number>(0);
  const mountedRef = useRef<boolean>(true);

  const scope = ctx.scope;
  const periodType = ctx.periodType;
  const periodEndDate = ctx.periodEndDate;

  const clearPendingDebounce = useCallback(() => {
    if (debounceTimerRef.current !== null) {
      clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
  }, []);

  const executeSimulation = useCallback(
    async (
      targetShocks: StressUiShocks,
      targetPinnedA: PinnedScenarioA | null,
      targetName: string,
    ) => {
      // Abort any prior in-flight request before emitting the next simulation call.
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
      });

      try {
        const response = await runStressTest(requestBody, {
          signal: controller.signal,
        });
        if (!mountedRef.current || controller.signal.aborted || seq !== requestSeqRef.current) {
          return;
        }
        setResult(response);
        setBulkhead503(false);
        setErrorMessage(null);
      } catch (err) {
        if (
          !mountedRef.current ||
          controller.signal.aborted ||
          isAbortError(err) ||
          seq !== requestSeqRef.current
        ) {
          return;
        }
        if (err instanceof ApiError && err.status === 503) {
          setBulkhead503(true);
          setErrorMessage(null);
        } else {
          setBulkhead503(false);
          setErrorMessage(
            err instanceof Error
              ? err.message
              : "Không thể chạy mô phỏng stress-test. Vui lòng thử lại.",
          );
        }
      } finally {
        if (mountedRef.current && seq === requestSeqRef.current) {
          setIsFetching(false);
        }
      }
    },
    [periodEndDate, periodType, scope],
  );

  useEffect(() => {
    mountedRef.current = true;
    clearPendingDebounce();
    void executeSimulation(shocksRef.current, pinnedARef.current, scenarioNameRef.current);

    return () => {
      mountedRef.current = false;
      clearPendingDebounce();
      abortControllerRef.current?.abort();
    };
  }, [clearPendingDebounce, executeSimulation]);

  const scheduleDebouncedSimulation = useCallback(
    (nextShocks: StressUiShocks, nextName: string) => {
      clearPendingDebounce();
      debounceTimerRef.current = setTimeout(() => {
        debounceTimerRef.current = null;
        void executeSimulation(nextShocks, pinnedARef.current, nextName);
      }, STRESS_DEBOUNCE_MS);
    },
    [clearPendingDebounce, executeSimulation],
  );

  const handleUpdateShock = useCallback(
    (key: keyof StressUiShocks, nextVal: number) => {
      const next = clampStressUiShocks({
        ...shocksRef.current,
        [key]: nextVal,
      });
      shocksRef.current = next;
      scenarioNameRef.current = "Custom Stress";
      setShocks(next);
      setScenarioName("Custom Stress");
      scheduleDebouncedSimulation(next, "Custom Stress");
    },
    [scheduleDebouncedSimulation],
  );

  const handleResetFx = useCallback(() => {
    void triggerFilterToggleHaptic();
    clearPendingDebounce();
    const next = clampStressUiShocks({
      ...shocksRef.current,
      fxDepreciationPct: 0,
    });
    shocksRef.current = next;
    scenarioNameRef.current = "Custom Stress";
    setShocks(next);
    setScenarioName("Custom Stress");
    void executeSimulation(next, pinnedARef.current, "Custom Stress");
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

  const pinnedSectorMap = useMemo<ReadonlyMap<string, StressSectorSummaryItem> | undefined>(() => {
    if (!pinnedA) return undefined;
    const map = new Map<string, StressSectorSummaryItem>();
    for (const s of pinnedA.response.sector_summary) {
      map.set(s.icb_code_level2, s);
    }
    return map;
  }, [pinnedA]);

  const displayedIssuers = useMemo(() => {
    if (!result) return [];
    return issuerTab === "newly"
      ? result.newly_distressed_issuers
      : result.top_stressed_issuers;
  }, [issuerTab, result]);

  const periodSubtitle = `${STATEMENT_SCOPE_LABELS[scope]} · ${formatPeriodLabelVi(
    periodEndDate,
    periodType,
  )}`;

  return (
    <View testID="s20-stress-test-screen" style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar
        variant="push"
        title="Stress-Test Vĩ mô"
        subtitle={`IMF WP/15/216 · ${periodSubtitle}`}
      />

      <ScrollView
        style={styles.flexOne}
        contentInsetAdjustmentBehavior="automatic"
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{
          paddingHorizontal: gutter,
          paddingTop: spacing[3],
          paddingBottom: spacing[6],
          gap: spacing[3],
        }}
      >
        <View
          style={[
            styles.card,
            {
              backgroundColor: colors.surface.surface,
              borderColor: colors.border.default,
              borderRadius: radius.lg,
              padding: spacing[3],
              gap: spacing["2_5"],
            },
          ]}
        >
          <View style={[styles.sectionHeader, { gap: spacing[2] }]}>
            <Text
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.sectionTitle.fontSize,
                fontWeight: "700",
                flex: 1,
              }}
            >
              Tham số cú sốc vĩ mô
            </Text>
            {pinnedA ? (
              <Button
                testID="s20-unpin-scenario-a-btn-top"
                title="Đã ghim A"
                variant="secondary"
                size="sm"
                onPress={handleUnpinScenarioA}
              />
            ) : (
              <Button
                testID="s20-pin-scenario-a-btn"
                title="Ghim Kịch bản A"
                variant="secondary"
                size="sm"
                disabled={!result}
                onPress={handlePinScenarioA}
              />
            )}
          </View>

          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={{ gap: spacing["1_5"] }}
          >
            {STRESS_PRESETS.map((preset) => {
              const isSelected =
                shocks.revenuePct === preset.shocks.revenuePct &&
                shocks.grossMarginPp === preset.shocks.grossMarginPp &&
                shocks.interestRateBps === preset.shocks.interestRateBps &&
                shocks.fxDepreciationPct === preset.shocks.fxDepreciationPct;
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
                      backgroundColor: isSelected
                        ? colors.brand.accentSoft
                        : colors.surface.surfaceMuted,
                      borderColor: isSelected
                        ? colors.brand.accentInk
                        : colors.border.default,
                      borderRadius: radius.pill,
                      paddingHorizontal: spacing[3],
                      paddingVertical: spacing["1_5"],
                    },
                  ]}
                >
                  <Text
                    style={{
                      color: isSelected ? colors.brand.accentInk : colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: isSelected ? "700" : "600",
                    }}
                  >
                    {preset.label}
                  </Text>
                </Pressable>
              );
            })}
          </ScrollView>

          <View style={{ gap: spacing[2] }}>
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
              helperText="Phạm vi hợp lệ: -50 đến +20 điểm %."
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
              helperText="Phạm vi hợp lệ: -500 đến +1.500 bps (100 bps = 1%)."
              onChangeValue={(v) => handleUpdateShock("interestRateBps", v)}
            />

            <NumericDirectInput
              testID="s20-shock-fx"
              label="Giảm giá VND / USD"
              value={shocks.fxDepreciationPct}
              min={STRESS_SHOCK_BOUNDS.fxDepreciationPct.uiMin}
              max={STRESS_SHOCK_BOUNDS.fxDepreciationPct.uiMax}
              step={STRESS_SHOCK_BOUNDS.fxDepreciationPct.step}
              unit={STRESS_SHOCK_BOUNDS.fxDepreciationPct.unit}
              helperText="Phạm vi hợp lệ: -30% đến +50% (áp dụng cho DN có công bố nợ ngoại tệ)."
              onChangeValue={(v) => handleUpdateShock("fxDepreciationPct", v)}
            />

            {shocks.fxDepreciationPct !== 0 &&
            result &&
            result.fx_disclosed_issuers_count === 0 ? (
              <View
                testID="s20-fx-undisclosed-banner"
                style={[
                  styles.fxBanner,
                  {
                    backgroundColor: colors.risk.midSoft,
                    borderColor: colors.risk.mid,
                    borderRadius: radius.md,
                    padding: spacing["2_5"],
                    gap: spacing[2],
                  },
                ]}
              >
                <View>
                  <Text
                    style={{
                      color: colors.risk.mid,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.label.fontSize,
                      fontWeight: "700",
                    }}
                  >
                    Chưa có doanh nghiệp công bố dư nợ ngoại tệ (PIT)
                  </Text>
                  <Text
                    style={{
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      lineHeight: typography.scale.caption.lineHeight,
                      marginTop: 2,
                    }}
                  >
                    Không có doanh nghiệp nào trong kỳ hiện tại công bố dư nợ ngoại tệ ròng, nên cú sốc tỷ giá khác 0% giữ các chỉ số nợ phụ thuộc ngoại tệ ở mức 0 / N/A.
                  </Text>
                </View>
                <Button
                  testID="s20-reset-fx-btn"
                  title="Đặt FX về 0%"
                  variant="secondary"
                  size="sm"
                  onPress={handleResetFx}
                />
              </View>
            ) : null}
          </View>
        </View>

        {bulkhead503 ? (
          <Bulkhead503Banner onRetry={handleRetrySimulation} retrying={isFetching} />
        ) : null}

        {errorMessage ? (
          <ErrorRetry
            testID="s20-error-banner"
            title="Không thể hoàn tất mô phỏng"
            message={errorMessage}
            onRetry={handleRetrySimulation}
          />
        ) : null}

        {!result && isFetching ? (
          <View testID="s20-loading-skeleton" style={{ gap: spacing[3] }}>
            <SkeletonShimmer height={140} />
            <SkeletonShimmer height={220} />
          </View>
        ) : result ? (
          <>
            <StressMarketSummaryCard result={result} isFetching={isFetching} />

            {pinnedA ? (
              <ScenarioCompareCard
                pinnedA={pinnedA}
                currentB={result}
                currentShocks={shocks}
                onUnpin={handleUnpinScenarioA}
              />
            ) : null}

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
              <Text
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.sectionTitle.fontSize,
                  fontWeight: "700",
                }}
              >
                Tỷ trọng nợ rủi ro theo ngành (ICB cấp 2)
              </Text>
              <StressImpactSvg
                testID="s20-stress-impact"
                sectors={result.sector_summary}
                pinnedSectorMap={pinnedSectorMap}
              />
            </View>

            <View style={{ gap: spacing[2] }}>
              <SegmentedTabs
                testID="s20-issuer-list-tabs"
                options={ISSUER_LIST_TABS}
                value={issuerTab}
                onChange={setIssuerTab}
              />

              {displayedIssuers.length === 0 ? (
                <EmptyState
                  testID="s20-issuers-empty"
                  title={
                    issuerTab === "newly"
                      ? "Không có doanh nghiệp mới vượt ngưỡng ICR < 1"
                      : "Không có doanh nghiệp chịu áp lực nổi bật"
                  }
                  description="Thử tăng mức cú sốc doanh thu hoặc lãi suất để quan sát độ nhạy."
                />
              ) : (
                <View style={{ gap: spacing[2] }}>
                  {displayedIssuers.slice(0, 20).map((item) => (
                    <StressIssuerRowCard
                      key={item.issuer_id || item.ticker}
                      item={item}
                      pinnedScenarioA={pinnedA}
                      onPressTicker={(t) =>
                        router.push(`/companies/${encodeURIComponent(t)}` as Href)
                      }
                    />
                  ))}
                </View>
              )}
            </View>
          </>
        ) : null}

        <LegalFooter showLaws />
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
  },
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  sectionHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  presetChip: {
    minHeight: 34,
    borderWidth: 1,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
  fxBanner: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
