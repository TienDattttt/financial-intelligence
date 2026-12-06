import React, { useState } from "react";
import { ScrollView, StyleSheet, View, useWindowDimensions } from "react-native";

import {
  useMetaDictionaryQuery,
  useMetaModelCardQuery,
  useQualitySummaryQuery,
} from "@/api/queries/private-b2b-ops";
import {
  ContinuityTopBar,
  ErrorRetry,
  LegalFooter,
  SegmentedTabs,
  SkeletonShimmer,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  DictionaryTabView,
  ModelCardTabView,
  Tt99MrmTabView,
} from "./methodology-parts";

type MethodologyTab = "dictionary" | "model" | "tt99";

const TAB_OPTIONS: readonly TabOption<MethodologyTab>[] = [
  { key: "dictionary", label: "Từ điển & Cảnh báo", testID: "s22-tab-dictionary" },
  { key: "model", label: "Thẻ Mô hình", testID: "s22-tab-model" },
  { key: "tt99", label: "TT99/2025 & MRM", testID: "s22-tab-tt99" },
];

export function MethodologyScreen(): React.ReactElement {
  const { width } = useWindowDimensions();
  const { colors, platform, spacing } = useTheme();
  const [activeTab, setActiveTab] = useState<MethodologyTab>("dictionary");

  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const dictionaryQuery = useMetaDictionaryQuery();
  const modelCardQuery = useMetaModelCardQuery();
  const qualitySummaryQuery = useQualitySummaryQuery(25, 0);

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
          paddingBottom: spacing[8],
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
              message={dictionaryQuery.error.message}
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
              message={modelCardQuery.error.message}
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
              message={modelCardQuery.error.message}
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
