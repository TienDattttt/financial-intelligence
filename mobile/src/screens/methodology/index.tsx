import React, { useContext, useMemo, useState } from "react";
import { ScrollView, StyleSheet, View, useWindowDimensions } from "react-native";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { ApiError } from "@/api/client";
import { useMarketOverviewQuery } from "@/api/queries/overview";
import {
  type AuditQuarantineItem,
  useMetaDictionaryQuery,
  useMetaModelCardQuery,
  usePublicQualityQuarantineQuery,
  useQualitySummaryQuery,
} from "@/api/queries/private-b2b-ops";
import { sanitizeClientError } from "@/api/sanitizer";
import {
  ContinuityTopBar,
  ErrorRetry,
  LegalFooter,
  SegmentedTabs,
  SkeletonShimmer,
  type TabOption,
} from "@/components";
import { useGlobalContext } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  DictionaryTabView,
  ModelCardTabView,
  Tt99MrmTabView,
} from "./methodology-parts";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };
const QUARANTINE_PAGE_SIZE = 10;

function formatErrorVi(err: unknown): string {
  return err instanceof ApiError
    ? err.message
    : sanitizeClientError(err instanceof Error ? err.message : "", 0);
}

export type MethodologyTab = "dictionary" | "model" | "tt99";

export function parseMethodologyTab(raw: string | null | undefined): MethodologyTab {
  const key = typeof raw === "string" ? raw.trim().toLowerCase() : "";
  if (key === "models" || key === "model") return "model";
  if (key === "quality" || key === "tt99") return "tt99";
  return "dictionary";
}

const TAB_OPTIONS: readonly TabOption<MethodologyTab>[] = [
  { key: "dictionary", label: "Từ điển", testID: "s22-tab-dictionary" },
  { key: "model", label: "Thẻ Mô hình", testID: "s22-tab-model" },
  { key: "tt99", label: "TT99 & MRM", testID: "s22-tab-tt99" },
];

export interface MethodologyScreenProps {
  readonly initialTab?: string | null;
}

export function MethodologyScreen({
  initialTab,
}: MethodologyScreenProps = {}): React.ReactElement {
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, spacing } = useTheme();
  const { scope, periodType } = useGlobalContext();

  const parsedInitialTab = useMemo(() => parseMethodologyTab(initialTab), [initialTab]);
  const [activeTab, setActiveTab] = useState<MethodologyTab>(parsedInitialTab);
  const [prevInitialTab, setPrevInitialTab] = useState<MethodologyTab>(parsedInitialTab);
  const [quarantineOffset, setQuarantineOffset] = useState(0);
  const [accumulatedQuarantine, setAccumulatedQuarantine] = useState<AuditQuarantineItem[]>([]);
  const [prevQuarantineData, setPrevQuarantineData] = useState<
    readonly AuditQuarantineItem[] | undefined
  >(undefined);

  if (prevInitialTab !== parsedInitialTab) {
    setPrevInitialTab(parsedInitialTab);
    setActiveTab(parsedInitialTab);
  }

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const dictionaryQuery = useMetaDictionaryQuery();
  const modelCardQuery = useMetaModelCardQuery();
  const qualitySummaryQuery = useQualitySummaryQuery(25, 0);
  const marketOverviewQuery = useMarketOverviewQuery({
    scope,
    periodType,
    enabled: activeTab === "tt99",
  });
  const quarantineQuery = usePublicQualityQuarantineQuery(
    QUARANTINE_PAGE_SIZE,
    quarantineOffset,
    { enabled: activeTab === "tt99" },
  );

  const incomingQuarantine = quarantineQuery.data?.items;
  if (incomingQuarantine && incomingQuarantine !== prevQuarantineData) {
    setPrevQuarantineData(incomingQuarantine);
    if (quarantineOffset === 0) {
      setAccumulatedQuarantine(incomingQuarantine);
    } else {
      setAccumulatedQuarantine((prev) => {
        const seen = new Set(
          prev.map((it) => `${it.filing_id}|${it.rule_code}|${it.period_end_date}`),
        );
        const next = [...prev];
        for (const item of incomingQuarantine) {
          const key = `${item.filing_id}|${item.rule_code}|${item.period_end_date}`;
          if (!seen.has(key)) {
            seen.add(key);
            next.push(item);
          }
        }
        return next;
      });
    }
  }

  const quarantineItems =
    accumulatedQuarantine.length > 0
      ? accumulatedQuarantine
      : (quarantineQuery.data?.items ?? []);
  const quarantineTotal = quarantineQuery.data?.total ?? quarantineItems.length;
  const hasMoreQuarantine = quarantineItems.length < quarantineTotal;

  return (
    <View testID="s22-methodology-screen" style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar
        variant="push"
        title="Phương pháp luận & Từ điển"
        subtitle="Minh bạch công thức, kiểm chứng mô hình & MRM"
      />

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
        <SegmentedTabs
          testID="s22-tabs"
          options={TAB_OPTIONS}
          value={activeTab}
          onChange={setActiveTab}
        />

        {activeTab === "dictionary" ? (
          dictionaryQuery.isLoading ? (
            <SkeletonShimmer height={160} />
          ) : dictionaryQuery.isError ? (
            <ErrorRetry
              message={formatErrorVi(dictionaryQuery.error)}
              onRetry={() => {
                void dictionaryQuery.refetch();
              }}
            />
          ) : !dictionaryQuery.data && dictionaryQuery.fetchStatus === "paused" ? (
            <ErrorRetry
              testID="s22-offline-retry"
              title="Đang ngoại tuyến · Chưa có dữ liệu lưu sẵn"
              message="Thiết bị đang mất kết nối mạng và chưa có bản lưu từ điển chỉ tiêu."
              onRetry={() => {
                void dictionaryQuery.refetch();
              }}
            />
          ) : dictionaryQuery.data ? (
            <DictionaryTabView dictionary={dictionaryQuery.data} />
          ) : null
        ) : null}

        {activeTab === "model" ? (
          modelCardQuery.isLoading ? (
            <SkeletonShimmer height={160} />
          ) : modelCardQuery.isError ? (
            <ErrorRetry
              message={formatErrorVi(modelCardQuery.error)}
              onRetry={() => {
                void modelCardQuery.refetch();
              }}
            />
          ) : !modelCardQuery.data && modelCardQuery.fetchStatus === "paused" ? (
            <ErrorRetry
              testID="s22-offline-retry"
              title="Đang ngoại tuyến · Chưa có dữ liệu lưu sẵn"
              message="Thiết bị đang mất kết nối mạng và chưa có bản lưu thẻ mô hình."
              onRetry={() => {
                void modelCardQuery.refetch();
              }}
            />
          ) : modelCardQuery.data ? (
            <ModelCardTabView modelCard={modelCardQuery.data} />
          ) : null
        ) : null}

        {activeTab === "tt99" ? (
          modelCardQuery.isLoading && qualitySummaryQuery.isLoading ? (
            <SkeletonShimmer height={160} />
          ) : modelCardQuery.isError && qualitySummaryQuery.isError ? (
            <ErrorRetry
              message={formatErrorVi(modelCardQuery.error)}
              onRetry={() => {
                void modelCardQuery.refetch();
                void qualitySummaryQuery.refetch();
              }}
            />
          ) : !modelCardQuery.data &&
            !qualitySummaryQuery.data &&
            (modelCardQuery.fetchStatus === "paused" ||
              qualitySummaryQuery.fetchStatus === "paused") ? (
            <ErrorRetry
              testID="s22-offline-retry"
              title="Đang ngoại tuyến · Chưa có dữ liệu lưu sẵn"
              message="Thiết bị đang mất kết nối mạng và chưa có bản lưu dữ liệu TT99/2025 & MRM."
              onRetry={() => {
                void modelCardQuery.refetch();
                void qualitySummaryQuery.refetch();
              }}
            />
          ) : (
            <Tt99MrmTabView
              modelCard={modelCardQuery.data}
              qualitySummary={qualitySummaryQuery.data}
              snapshotOverview={marketOverviewQuery.data}
              quarantineItems={quarantineItems}
              quarantineTotal={quarantineTotal}
              hasMoreQuarantine={hasMoreQuarantine}
              loadingMoreQuarantine={quarantineQuery.isFetching && quarantineOffset > 0}
              onLoadMoreQuarantine={() => setQuarantineOffset((prev) => prev + QUARANTINE_PAGE_SIZE)}
            />
          )
        ) : null}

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
});
