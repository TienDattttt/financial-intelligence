import React, { useCallback, useEffect, useState } from "react";
import { Platform, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import { useMetaPeriodsQuery } from "@/api/queries/meta-and-issuers";
import {
  DEFAULT_SCREENER_FILTERS,
  type ScreenerAltmanZone,
  type ScreenerBeneishFlag,
  type ScreenerExchange,
  type ScreenerFiltersState,
  type ScreenerRiskTier,
} from "@/api/queries/screener";
import { RISK_TIER_LEGAL_LABEL_VI, sanitizeTextVi } from "@/compliance/legal";
import {
  Button,
  ContinuitySheet,
  ContinuitySheetScrollView,
  ContinuitySheetTextInput,
  type ContinuitySheetRef,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { triggerFilterToggleHaptic, triggerPrimaryActionHaptic } from "@/utils/haptics";

export interface ScreenerFilterSheetProps {
  readonly sheetRef: React.RefObject<ContinuitySheetRef | null>;
  readonly filters: ScreenerFiltersState;
  readonly onApply: (next: ScreenerFiltersState) => void;
  readonly onReset: () => void;
}

const EXCHANGE_OPTIONS: readonly { key: ScreenerExchange | "ALL"; label: string }[] = [
  { key: "ALL", label: "Tất cả" },
  { key: "HOSE", label: "HOSE" },
  { key: "HNX", label: "HNX" },
  { key: "UPCOM", label: "UPCOM" },
];

const RISK_TIERS: readonly ScreenerRiskTier[] = ["R1", "R2", "R3", "R4", "R5"];

const ALTMAN_OPTIONS: readonly { key: ScreenerAltmanZone | "ALL"; label: string }[] = [
  { key: "ALL", label: "Tất cả" },
  { key: "SAFE_ZONE", label: "An toàn" },
  { key: "GREY_ZONE", label: "Vùng xám" },
  { key: "DISTRESS_ZONE", label: "Nguy cơ" },
];

const BENEISH_OPTIONS: readonly { key: ScreenerBeneishFlag | "ALL"; label: string }[] = [
  { key: "ALL", label: "Tất cả" },
  { key: "VALID", label: "Hợp lệ" },
  { key: "HIGH_MANIPULATION_RISK_SCREEN", label: "Nghi ngờ điều chỉnh LN" },
  { key: "MIXED_TAXONOMY", label: "Giao thời chuẩn mực" },
];

const FSCORE_OPTIONS: readonly (number | null)[] = [null, 4, 6, 7, 8];

function parseNumericInput(raw: string): number | null {
  const cleaned = raw.trim().replace(",", ".");
  if (!cleaned) return null;
  const parsed = Number(cleaned);
  return Number.isFinite(parsed) ? parsed : null;
}

function formatNumericDraft(val: number | null): string {
  return val !== null && Number.isFinite(val) ? String(val) : "";
}

interface FilterChipProps {
  readonly label: string;
  readonly selected: boolean;
  readonly onPress: () => void;
  readonly testID?: string;
}

function FilterChip({
  label,
  selected,
  onPress,
  testID,
}: FilterChipProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  return (
    <Pressable
      testID={testID}
      onPress={() => {
        void triggerFilterToggleHaptic();
        onPress();
      }}
      accessibilityRole="button"
      accessibilityLabel={`Bộ lọc ${label}`}
      accessibilityState={{ selected }}
      hitSlop={{ top: 4, bottom: 4, left: 2, right: 2 }}
      style={({ pressed }) => [
        styles.chip,
        {
          backgroundColor: selected
            ? colors.brand.accentSoft
            : pressed
              ? colors.surface.surfaceHover
              : colors.surface.surfaceMuted,
          borderColor: selected ? colors.brand.accentInk : colors.border.default,
          borderRadius: radius.pill,
          paddingHorizontal: spacing[3],
        },
      ]}
    >
      <Text
        numberOfLines={1}
        style={{
          color: selected ? colors.brand.accentInk : colors.ink.primary,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.label.fontSize,
          lineHeight: typography.scale.label.lineHeight,
          fontWeight: selected ? "700" : "500",
        }}
      >
        {label}
      </Text>
    </Pressable>
  );
}

export function ScreenerFilterSheet({
  sheetRef,
  filters,
  onApply,
  onReset,
}: ScreenerFilterSheetProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const metaQuery = useMetaPeriodsQuery();
  const sectors = metaQuery.data?.sectors_level2 ?? [];

  const [draft, setDraft] = useState<ScreenerFiltersState>(filters);
  const [minRoeText, setMinRoeText] = useState<string>(() =>
    formatNumericDraft(filters.minRoePct),
  );
  const [maxRoeText, setMaxRoeText] = useState<string>(() =>
    formatNumericDraft(filters.maxRoePct),
  );
  const [minDeText, setMinDeText] = useState<string>(() =>
    formatNumericDraft(filters.minDebtToEquity),
  );
  const [maxDeText, setMaxDeText] = useState<string>(() =>
    formatNumericDraft(filters.maxDebtToEquity),
  );

  const syncDraftFromFilters = useCallback(() => {
    setDraft(filters);
    setMinRoeText(formatNumericDraft(filters.minRoePct));
    setMaxRoeText(formatNumericDraft(filters.maxRoePct));
    setMinDeText(formatNumericDraft(filters.minDebtToEquity));
    setMaxDeText(formatNumericDraft(filters.maxDebtToEquity));
  }, [filters]);

  useEffect(() => {
    syncDraftFromFilters();
  }, [syncDraftFromFilters]);

  const toggleRiskTier = useCallback((tier: ScreenerRiskTier) => {
    setDraft((curr) => {
      const exists = curr.riskTiers.includes(tier);
      return {
        ...curr,
        riskTiers: exists
          ? curr.riskTiers.filter((t) => t !== tier)
          : [...curr.riskTiers, tier],
      };
    });
  }, []);

  const handleApply = useCallback(() => {
    void triggerPrimaryActionHaptic();
    const nextFilters: ScreenerFiltersState = {
      ...draft,
      minRoePct: parseNumericInput(minRoeText),
      maxRoePct: parseNumericInput(maxRoeText),
      minDebtToEquity: parseNumericInput(minDeText),
      maxDebtToEquity: parseNumericInput(maxDeText),
    };
    onApply(nextFilters);
    sheetRef.current?.dismiss();
  }, [draft, maxDeText, maxRoeText, minDeText, minRoeText, onApply, sheetRef]);

  const handleReset = useCallback(() => {
    void triggerFilterToggleHaptic();
    setDraft(DEFAULT_SCREENER_FILTERS);
    setMinRoeText("");
    setMaxRoeText("");
    setMinDeText("");
    setMaxDeText("");
    onReset();
    sheetRef.current?.dismiss();
  }, [onReset, sheetRef]);

  const inputStyle = [
    styles.numInput,
    {
      backgroundColor: colors.surface.surfaceMuted,
      borderColor: colors.border.strong,
      borderRadius: radius.md,
      color: colors.ink.primary,
      fontFamily: typography.fontFamily.monoPrimary,
      fontSize: typography.scale.body.fontSize,
      paddingHorizontal: spacing[3],
    },
  ];

  const sectionLabelStyle = {
    color: colors.ink.primary,
    fontFamily: typography.fontFamily.sansPrimary,
    fontSize: typography.scale.sectionTitle.fontSize,
    lineHeight: typography.scale.sectionTitle.lineHeight,
    fontWeight: "600" as const,
  };

  return (
    <ContinuitySheet
      testID="s07-filter-sheet"
      sheetRef={sheetRef}
      snapPoints={["58%", "92%"]}
      initialSnapIndex={1}
      onDismiss={syncDraftFromFilters}
      title="Bộ lọc đa tiêu chí"
      subtitle="Thu hẹp danh sách theo ngành, sàn, nhóm cảnh báo và chỉ số định lượng"
    >
      <View style={styles.container}>
        <ContinuitySheetScrollView
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{
            paddingHorizontal: spacing[4],
            paddingTop: spacing[3],
            paddingBottom: spacing[6],
            gap: spacing[4],
          }}
        >
          <View style={{ gap: spacing[2] }}>
            <Text style={sectionLabelStyle}>Ngành ICB cấp 2</Text>
            <ScrollView
              horizontal
              keyboardShouldPersistTaps="handled"
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={[styles.rowWrap, { gap: spacing[2] }]}
            >
              <FilterChip
                testID="s07-sector-all"
                label="Tất cả ngành"
                selected={draft.icbCodeLevel2 === null}
                onPress={() => setDraft((curr) => ({ ...curr, icbCodeLevel2: null }))}
              />
              {sectors.map((sec) => (
                <FilterChip
                  key={sec.icb_code_level2}
                  testID={`s07-sector-${sec.icb_code_level2}`}
                  label={sanitizeTextVi(sec.icb_name_level2, sec.icb_code_level2)}
                  selected={draft.icbCodeLevel2 === sec.icb_code_level2}
                  onPress={() =>
                    setDraft((curr) => ({
                      ...curr,
                      icbCodeLevel2:
                        curr.icbCodeLevel2 === sec.icb_code_level2
                          ? null
                          : sec.icb_code_level2,
                    }))
                  }
                />
              ))}
            </ScrollView>
          </View>

          <View style={{ gap: spacing[2] }}>
            <Text style={sectionLabelStyle}>Sàn giao dịch</Text>
            <View style={[styles.wrapContainer, { gap: spacing[2] }]}>
              {EXCHANGE_OPTIONS.map((opt) => (
                <FilterChip
                  key={opt.key}
                  testID={`s07-exchange-${opt.key}`}
                  label={opt.label}
                  selected={
                    opt.key === "ALL"
                      ? draft.exchange === null
                      : draft.exchange === opt.key
                  }
                  onPress={() =>
                    setDraft((curr) => ({
                      ...curr,
                      exchange: opt.key === "ALL" ? null : opt.key,
                    }))
                  }
                />
              ))}
            </View>
          </View>

          <View style={{ gap: spacing["1_5"] }}>
            <Text style={sectionLabelStyle}>{RISK_TIER_LEGAL_LABEL_VI}</Text>
            <View style={[styles.wrapContainer, { gap: spacing[2] }]}>
              {RISK_TIERS.map((tier) => (
                <FilterChip
                  key={tier}
                  testID={`s07-risk-${tier}`}
                  label={tier}
                  selected={draft.riskTiers.includes(tier)}
                  onPress={() => toggleRiskTier(tier)}
                />
              ))}
            </View>
          </View>

          <View style={{ gap: spacing[2] }}>
            <Text style={sectionLabelStyle}>Vùng Altman Z″</Text>
            <View style={[styles.wrapContainer, { gap: spacing[2] }]}>
              {ALTMAN_OPTIONS.map((opt) => (
                <FilterChip
                  key={opt.key}
                  testID={`s07-altman-${opt.key}`}
                  label={opt.label}
                  selected={
                    opt.key === "ALL"
                      ? draft.altmanZone === null
                      : draft.altmanZone === opt.key
                  }
                  onPress={() =>
                    setDraft((curr) => ({
                      ...curr,
                      altmanZone: opt.key === "ALL" ? null : opt.key,
                    }))
                  }
                />
              ))}
            </View>
          </View>

          <View style={{ gap: spacing[2] }}>
            <Text style={sectionLabelStyle}>Cờ Beneish M-Score</Text>
            <View style={[styles.wrapContainer, { gap: spacing[2] }]}>
              {BENEISH_OPTIONS.map((opt) => (
                <FilterChip
                  key={opt.key}
                  testID={`s07-beneish-${opt.key}`}
                  label={opt.label}
                  selected={
                    opt.key === "ALL"
                      ? draft.beneishFlag === null
                      : draft.beneishFlag === opt.key
                  }
                  onPress={() =>
                    setDraft((curr) => ({
                      ...curr,
                      beneishFlag: opt.key === "ALL" ? null : opt.key,
                    }))
                  }
                />
              ))}
            </View>
          </View>

          <View style={{ gap: spacing[2] }}>
            <Text style={sectionLabelStyle}>Piotroski F-Score tối thiểu</Text>
            <View style={[styles.wrapContainer, { gap: spacing[2] }]}>
              {FSCORE_OPTIONS.map((score) => (
                <FilterChip
                  key={score === null ? "all" : String(score)}
                  testID={score === null ? "s07-fscore-all" : `s07-fscore-${score}`}
                  label={score === null ? "Tất cả" : `≥ ${score}/9`}
                  selected={draft.minFScore === score}
                  onPress={() =>
                    setDraft((curr) => ({ ...curr, minFScore: score }))
                  }
                />
              ))}
            </View>
          </View>

          <View style={{ gap: spacing[2] }}>
            <Text style={sectionLabelStyle}>Khoảng ROE CĐ mẹ (%)</Text>
            <View style={[styles.rangeRow, { gap: spacing[2] }]}>
              <View style={styles.rangeCol}>
                <ContinuitySheetTextInput
                  testID="s07-roe-min"
                  value={minRoeText}
                  onChangeText={setMinRoeText}
                  keyboardType={
                    Platform.OS === "ios" ? "numbers-and-punctuation" : "decimal-pad"
                  }
                  placeholder="Từ %"
                  placeholderTextColor={colors.ink.subtle}
                  accessibilityLabel="ROE tối thiểu phần trăm"
                  style={inputStyle}
                />
              </View>
              <View style={styles.rangeCol}>
                <ContinuitySheetTextInput
                  testID="s07-roe-max"
                  value={maxRoeText}
                  onChangeText={setMaxRoeText}
                  keyboardType={
                    Platform.OS === "ios" ? "numbers-and-punctuation" : "decimal-pad"
                  }
                  placeholder="Đến %"
                  placeholderTextColor={colors.ink.subtle}
                  accessibilityLabel="ROE tối đa phần trăm"
                  style={inputStyle}
                />
              </View>
            </View>
          </View>

          <View style={{ gap: spacing[2] }}>
            <Text style={sectionLabelStyle}>Khoảng Nợ / VCSH (×)</Text>
            <View style={[styles.rangeRow, { gap: spacing[2] }]}>
              <View style={styles.rangeCol}>
                <ContinuitySheetTextInput
                  testID="s07-de-min"
                  value={minDeText}
                  onChangeText={setMinDeText}
                  keyboardType="decimal-pad"
                  placeholder="Từ lần"
                  placeholderTextColor={colors.ink.subtle}
                  accessibilityLabel="Nợ trên vốn chủ sở hữu tối thiểu"
                  style={inputStyle}
                />
              </View>
              <View style={styles.rangeCol}>
                <ContinuitySheetTextInput
                  testID="s07-de-max"
                  value={maxDeText}
                  onChangeText={setMaxDeText}
                  keyboardType="decimal-pad"
                  placeholder="Đến lần"
                  placeholderTextColor={colors.ink.subtle}
                  accessibilityLabel="Nợ trên vốn chủ sở hữu tối đa"
                  style={inputStyle}
                />
              </View>
            </View>
          </View>
        </ContinuitySheetScrollView>

        <View
          style={[
            styles.footerBar,
            {
              borderTopColor: colors.border.default,
              backgroundColor: colors.surface.surface,
              paddingHorizontal: spacing[4],
              paddingVertical: spacing[3],
              gap: spacing[2],
            },
          ]}
        >
          <Button
            testID="s07-reset-btn"
            title="Đặt lại"
            variant="secondary"
            size="md"
            onPress={handleReset}
            style={styles.footerBtn}
          />
          <Button
            testID="s07-apply-btn"
            title="Áp dụng"
            variant="primary"
            size="md"
            onPress={handleApply}
            style={styles.footerBtn}
          />
        </View>
      </View>
    </ContinuitySheet>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  rowWrap: {
    flexDirection: "row",
    alignItems: "center",
  },
  wrapContainer: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
  },
  chip: {
    minHeight: 38,
    minWidth: 44,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  rangeRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  rangeCol: {
    flex: 1,
    minWidth: 0,
  },
  numInput: {
    minHeight: 44,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  footerBar: {
    flexDirection: "row",
    alignItems: "center",
    borderTopWidth: 1,
  },
  footerBtn: {
    flex: 1,
  },
});
