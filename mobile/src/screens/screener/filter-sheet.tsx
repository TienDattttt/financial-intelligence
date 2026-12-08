import React, { useCallback, useContext, useMemo, useState } from "react";
import { Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { ScrollView } from "react-native-gesture-handler";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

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
  SegmentedTabs,
  type ContinuitySheetRef,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { triggerFilterToggleHaptic, triggerPrimaryActionHaptic } from "@/utils/haptics";

export interface ScreenerFilterSheetProps {
  readonly sheetRef: React.RefObject<ContinuitySheetRef | null>;
  readonly filters: ScreenerFiltersState;
  readonly onApply: (next: ScreenerFiltersState) => void;
  readonly onReset: () => void;
}

type FilterCategoryTab = "basic" | "risk" | "profit" | "valuation";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };
const FILTER_SHEET_SNAP_POINTS: (string | number)[] = ["62%", "92%"];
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
const ANOMALY_OPTIONS: readonly { key: "ALL" | "true" | "false"; label: string }[] = [
  { key: "ALL", label: "Tất cả" },
  { key: "true", label: "Ngoại lai" },
  { key: "false", label: "Bình thường" },
];
const CLUSTER_OPTIONS: readonly (number | null)[] = [null, 0, 1, 2, 3, 4, 5];

function parseNumericInput(raw: string): number | null {
  const cleaned = raw.trim().replace(",", ".");
  if (!cleaned) return null;
  const parsed = Number(cleaned);
  return Number.isFinite(parsed) ? parsed : null;
}

const formatNumericDraft = (val: number | null): string =>
  val !== null && Number.isFinite(val) ? String(val) : "";

interface RangeTextState {
  readonly minPd: string;
  readonly maxPd: string;
  readonly minRf: string;
  readonly maxRf: string;
  readonly minRoe: string;
  readonly maxRoe: string;
  readonly minRoa: string;
  readonly maxRoa: string;
  readonly minRevYoy: string;
  readonly maxRevYoy: string;
  readonly minLiabAssets: string;
  readonly maxLiabAssets: string;
  readonly minDe: string;
  readonly maxDe: string;
  readonly minCfo: string;
  readonly maxCfo: string;
  readonly minPe: string;
  readonly maxPe: string;
  readonly minPb: string;
  readonly maxPb: string;
  readonly minMcap: string;
  readonly maxMcap: string;
}

interface RangePresetOption {
  readonly label: string;
  readonly min: string;
  readonly max: string;
  readonly testID?: string;
}

interface RangeFieldConfig {
  readonly title: string;
  readonly minKey: keyof RangeTextState;
  readonly maxKey: keyof RangeTextState;
  readonly minPh: string;
  readonly maxPh: string;
  readonly minA11y: string;
  readonly maxA11y: string;
  readonly minTestID: string;
  readonly maxTestID: string;
  readonly signed?: boolean;
  readonly presets: readonly RangePresetOption[];
}

const RISK_RANGE_FIELDS: readonly RangeFieldConfig[] = [
  {
    title: "Xác suất kiệt quệ 1Y (%)",
    minKey: "minPd",
    maxKey: "maxPd",
    minPh: "Từ %",
    maxPh: "Đến %",
    minA11y: "Xác suất kiệt quệ tối thiểu phần trăm",
    maxA11y: "Xác suất kiệt quệ tối đa phần trăm",
    minTestID: "s07-pd-min",
    maxTestID: "s07-pd-max",
    presets: [
      { label: "≤ 5%", min: "", max: "5" },
      { label: "≥ 10%", min: "10", max: "" },
      { label: "≥ 20%", min: "20", max: "" },
    ],
  },
  {
    title: "Số cờ đỏ bất thường (0–10)",
    minKey: "minRf",
    maxKey: "maxRf",
    minPh: "Từ số cờ",
    maxPh: "Đến số cờ",
    minA11y: "Số cờ đỏ tối thiểu",
    maxA11y: "Số cờ đỏ tối đa",
    minTestID: "s07-rf-min",
    maxTestID: "s07-rf-max",
    presets: [
      { label: "0 cờ đỏ", min: "0", max: "0" },
      { label: "≤ 1 cờ", min: "", max: "1" },
      { label: "≥ 2 cờ", min: "2", max: "", testID: "s07-rf-preset-2plus" },
      { label: "≥ 3 cờ", min: "3", max: "" },
    ],
  },
];

const PROFIT_RANGE_FIELDS: readonly RangeFieldConfig[] = [
  {
    title: "Khoảng ROE CĐ mẹ (%)",
    minKey: "minRoe",
    maxKey: "maxRoe",
    minPh: "Từ %",
    maxPh: "Đến %",
    minA11y: "ROE tối thiểu phần trăm",
    maxA11y: "ROE tối đa phần trăm",
    minTestID: "s07-roe-min",
    maxTestID: "s07-roe-max",
    signed: true,
    presets: [
      { label: "≥ 10%", min: "10", max: "" },
      { label: "≥ 15%", min: "15", max: "" },
      { label: "≥ 20%", min: "20", max: "" },
    ],
  },
  {
    title: "Khoảng ROA (%)",
    minKey: "minRoa",
    maxKey: "maxRoa",
    minPh: "Từ %",
    maxPh: "Đến %",
    minA11y: "ROA tối thiểu phần trăm",
    maxA11y: "ROA tối đa phần trăm",
    minTestID: "s07-roa-min",
    maxTestID: "s07-roa-max",
    signed: true,
    presets: [
      { label: "≥ 5%", min: "5", max: "" },
      { label: "≥ 10%", min: "10", max: "" },
    ],
  },
  {
    title: "Tăng trưởng doanh thu YoY (%)",
    minKey: "minRevYoy",
    maxKey: "maxRevYoy",
    minPh: "Từ %",
    maxPh: "Đến %",
    minA11y: "Tăng trưởng doanh thu YoY tối thiểu",
    maxA11y: "Tăng trưởng doanh thu YoY tối đa",
    minTestID: "s07-rev-yoy-min",
    maxTestID: "s07-rev-yoy-max",
    signed: true,
    presets: [
      { label: "> 0%", min: "0", max: "" },
      { label: "≥ 15%", min: "15", max: "" },
      { label: "< 0%", min: "", max: "0" },
    ],
  },
  {
    title: "Khoảng Nợ / VCSH (×)",
    minKey: "minDe",
    maxKey: "maxDe",
    minPh: "Từ lần",
    maxPh: "Đến lần",
    minA11y: "Nợ trên vốn chủ sở hữu tối thiểu",
    maxA11y: "Nợ trên vốn chủ sở hữu tối đa",
    minTestID: "s07-de-min",
    maxTestID: "s07-de-max",
    presets: [
      { label: "≤ 1,0×", min: "", max: "1" },
      { label: "≥ 2,0×", min: "2", max: "" },
    ],
  },
  {
    title: "Nợ / Tổng tài sản (%)",
    minKey: "minLiabAssets",
    maxKey: "maxLiabAssets",
    minPh: "Từ %",
    maxPh: "Đến %",
    minA11y: "Tỷ lệ nợ trên tổng tài sản tối thiểu",
    maxA11y: "Tỷ lệ nợ trên tổng tài sản tối đa",
    minTestID: "s07-liab-assets-min",
    maxTestID: "s07-liab-assets-max",
    presets: [
      { label: "≤ 50%", min: "", max: "50" },
      { label: "≥ 70%", min: "70", max: "" },
    ],
  },
  {
    title: "Dòng tiền kinh doanh CFO TTM (tỷ VND)",
    minKey: "minCfo",
    maxKey: "maxCfo",
    minPh: "Từ tỷ",
    maxPh: "Đến tỷ",
    minA11y: "CFO TTM tối thiểu tỷ VND",
    maxA11y: "CFO TTM tối đa tỷ VND",
    minTestID: "s07-cfo-min",
    maxTestID: "s07-cfo-max",
    signed: true,
    presets: [
      { label: "CFO > 0", min: "0", max: "" },
      { label: "≥ 500 tỷ", min: "500", max: "" },
      { label: "CFO < 0", min: "", max: "0" },
    ],
  },
];

const VALUATION_RANGE_FIELDS: readonly RangeFieldConfig[] = [
  {
    title: "P/E TTM (×)",
    minKey: "minPe",
    maxKey: "maxPe",
    minPh: "Từ lần",
    maxPh: "Đến lần",
    minA11y: "P/E TTM tối thiểu",
    maxA11y: "P/E TTM tối đa",
    minTestID: "s07-pe-min",
    maxTestID: "s07-pe-max",
    presets: [
      { label: "≤ 10×", min: "0", max: "10", testID: "s07-pe-preset-10" },
      { label: "≤ 12×", min: "0", max: "12" },
      { label: "≤ 15×", min: "0", max: "15" },
    ],
  },
  {
    title: "P/B (×)",
    minKey: "minPb",
    maxKey: "maxPb",
    minPh: "Từ lần",
    maxPh: "Đến lần",
    minA11y: "P/B tối thiểu",
    maxA11y: "P/B tối đa",
    minTestID: "s07-pb-min",
    maxTestID: "s07-pb-max",
    presets: [
      { label: "≤ 1,0×", min: "0", max: "1" },
      { label: "≤ 1,5×", min: "0", max: "1.5" },
      { label: "≤ 2,0×", min: "0", max: "2" },
    ],
  },
  {
    title: "Vốn hóa thị trường (tỷ VND)",
    minKey: "minMcap",
    maxKey: "maxMcap",
    minPh: "Từ tỷ",
    maxPh: "Đến tỷ",
    minA11y: "Vốn hóa thị trường tối thiểu tỷ VND",
    maxA11y: "Vốn hóa thị trường tối đa tỷ VND",
    minTestID: "s07-mcap-min",
    maxTestID: "s07-mcap-max",
    presets: [
      { label: "≥ 1.000 tỷ", min: "1000", max: "" },
      { label: "≥ 5.000 tỷ", min: "5000", max: "" },
      { label: "≥ 10.000 tỷ", min: "10000", max: "" },
    ],
  },
];

function buildRangeTextState(f: ScreenerFiltersState): RangeTextState {
  return {
    minPd: formatNumericDraft(f.minDistressProbPct),
    maxPd: formatNumericDraft(f.maxDistressProbPct),
    minRf: formatNumericDraft(f.minRedFlags),
    maxRf: formatNumericDraft(f.maxRedFlags),
    minRoe: formatNumericDraft(f.minRoePct),
    maxRoe: formatNumericDraft(f.maxRoePct),
    minRoa: formatNumericDraft(f.minRoaPct),
    maxRoa: formatNumericDraft(f.maxRoaPct),
    minRevYoy: formatNumericDraft(f.minRevenueGrowthYoyPct),
    maxRevYoy: formatNumericDraft(f.maxRevenueGrowthYoyPct),
    minLiabAssets: formatNumericDraft(f.minLiabilitiesToAssetsPct),
    maxLiabAssets: formatNumericDraft(f.maxLiabilitiesToAssetsPct),
    minDe: formatNumericDraft(f.minDebtToEquity),
    maxDe: formatNumericDraft(f.maxDebtToEquity),
    minCfo: formatNumericDraft(f.minCfoTtmBn),
    maxCfo: formatNumericDraft(f.maxCfoTtmBn),
    minPe: formatNumericDraft(f.minPeTtm),
    maxPe: formatNumericDraft(f.maxPeTtm),
    minPb: formatNumericDraft(f.minPbRatio),
    maxPb: formatNumericDraft(f.maxPbRatio),
    minMcap: formatNumericDraft(f.minMarketCapBnVnd),
    maxMcap: formatNumericDraft(f.maxMarketCapBnVnd),
  };
}

function FilterChip({
  label,
  selected,
  onPress,
  testID,
}: {
  readonly label: string;
  readonly selected: boolean;
  readonly onPress: () => void;
  readonly testID?: string;
}): React.ReactElement {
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
          backgroundColor: selected ? colors.brand.accentSoft : pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted,
          borderColor: selected ? colors.brand.accentInk : colors.border.default,
          borderRadius: radius.pill,
          paddingHorizontal: spacing[3],
        },
      ]}
    >
      <Text numberOfLines={1} style={[typography.scale.label, { color: selected ? colors.brand.accentInk : colors.ink.primary, fontWeight: selected ? "700" : "500" }]}>
        {label}
      </Text>
    </Pressable>
  );
}

function RangeFieldBlock({
  cfg,
  ranges,
  onSetRange,
}: {
  readonly cfg: RangeFieldConfig;
  readonly ranges: RangeTextState;
  readonly onSetRange: (key: keyof RangeTextState, value: string) => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const minVal = ranges[cfg.minKey];
  const maxVal = ranges[cfg.maxKey];
  const keyboardType = cfg.signed && Platform.OS === "ios" ? "numbers-and-punctuation" : "decimal-pad";
  const inputStyle = [
    styles.numInput,
    typography.scale.bodyCompact,
    { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.strong, borderRadius: radius.md, color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, paddingHorizontal: spacing[3] },
  ];

  return (
    <View style={{ gap: spacing[2] }}>
      <Text style={[typography.scale.sectionTitle, { color: colors.ink.primary }]}>{cfg.title}</Text>
      <View style={[styles.wrapContainer, { gap: spacing["1_5"] }]}>
        {cfg.presets.map((preset) => {
          const isSelected = minVal === preset.min && maxVal === preset.max;
          return (
            <FilterChip
              key={preset.label}
              testID={preset.testID}
              label={preset.label}
              selected={isSelected}
              onPress={() => {
                onSetRange(cfg.minKey, isSelected ? "" : preset.min);
                onSetRange(cfg.maxKey, isSelected ? "" : preset.max);
              }}
            />
          );
        })}
      </View>
      <View style={[styles.rangeRow, { gap: spacing[2] }]}>
        <View style={styles.rangeCol}>
          <ContinuitySheetTextInput
            testID={cfg.minTestID}
            value={minVal}
            onChangeText={(v) => onSetRange(cfg.minKey, v)}
            keyboardType={keyboardType}
            placeholder={cfg.minPh}
            placeholderTextColor={colors.ink.subtle}
            accessibilityLabel={cfg.minA11y}
            style={inputStyle}
          />
        </View>
        <View style={styles.rangeCol}>
          <ContinuitySheetTextInput
            testID={cfg.maxTestID}
            value={maxVal}
            onChangeText={(v) => onSetRange(cfg.maxKey, v)}
            keyboardType={keyboardType}
            placeholder={cfg.maxPh}
            placeholderTextColor={colors.ink.subtle}
            accessibilityLabel={cfg.maxA11y}
            style={inputStyle}
          />
        </View>
      </View>
    </View>
  );
}

export function ScreenerFilterSheet({
  sheetRef,
  filters,
  onApply,
  onReset,
}: ScreenerFilterSheetProps): React.ReactElement {
  const { colors, spacing, typography } = useTheme();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const metaQuery = useMetaPeriodsQuery();
  const sectors = metaQuery.data?.sectors_level2 ?? [];

  const [category, setCategory] = useState<FilterCategoryTab>("basic");
  const [draft, setDraft] = useState<ScreenerFiltersState>(filters);
  const [ranges, setRanges] = useState<RangeTextState>(() => buildRangeTextState(filters));
  const [prevSyncedFilters, setPrevSyncedFilters] = useState<ScreenerFiltersState>(filters);

  if (prevSyncedFilters !== filters) {
    setPrevSyncedFilters(filters);
    setDraft(filters);
    setRanges(buildRangeTextState(filters));
  }

  const syncDraftFromFilters = useCallback(() => {
    setDraft(filters);
    setRanges(buildRangeTextState(filters));
  }, [filters]);

  const setRangeField = useCallback((key: keyof RangeTextState, value: string) => {
    setRanges((prev) => ({ ...prev, [key]: value }));
  }, []);

  const toggleRiskTier = useCallback((tier: ScreenerRiskTier) => {
    setDraft((curr) => ({
      ...curr,
      riskTiers: curr.riskTiers.includes(tier)
        ? curr.riskTiers.filter((t) => t !== tier)
        : [...curr.riskTiers, tier],
    }));
  }, []);

  const handleApply = useCallback(() => {
    void triggerPrimaryActionHaptic();
    onApply({
      ...draft,
      minDistressProbPct: parseNumericInput(ranges.minPd),
      maxDistressProbPct: parseNumericInput(ranges.maxPd),
      minRedFlags: parseNumericInput(ranges.minRf),
      maxRedFlags: parseNumericInput(ranges.maxRf),
      minRoePct: parseNumericInput(ranges.minRoe),
      maxRoePct: parseNumericInput(ranges.maxRoe),
      minRoaPct: parseNumericInput(ranges.minRoa),
      maxRoaPct: parseNumericInput(ranges.maxRoa),
      minRevenueGrowthYoyPct: parseNumericInput(ranges.minRevYoy),
      maxRevenueGrowthYoyPct: parseNumericInput(ranges.maxRevYoy),
      minLiabilitiesToAssetsPct: parseNumericInput(ranges.minLiabAssets),
      maxLiabilitiesToAssetsPct: parseNumericInput(ranges.maxLiabAssets),
      minDebtToEquity: parseNumericInput(ranges.minDe),
      maxDebtToEquity: parseNumericInput(ranges.maxDe),
      minCfoTtmBn: parseNumericInput(ranges.minCfo),
      maxCfoTtmBn: parseNumericInput(ranges.maxCfo),
      minPeTtm: parseNumericInput(ranges.minPe),
      maxPeTtm: parseNumericInput(ranges.maxPe),
      minPbRatio: parseNumericInput(ranges.minPb),
      maxPbRatio: parseNumericInput(ranges.maxPb),
      minMarketCapBnVnd: parseNumericInput(ranges.minMcap),
      maxMarketCapBnVnd: parseNumericInput(ranges.maxMcap),
    });
    sheetRef.current?.dismiss();
  }, [draft, onApply, ranges, sheetRef]);

  const handleReset = useCallback(() => {
    void triggerFilterToggleHaptic();
    setDraft(DEFAULT_SCREENER_FILTERS);
    setRanges(buildRangeTextState(DEFAULT_SCREENER_FILTERS));
    onReset();
    sheetRef.current?.dismiss();
  }, [onReset, sheetRef]);

  const categoryTabs = useMemo<readonly TabOption<FilterCategoryTab>[]>(() => {
    const basicCount =
      (draft.icbCodeLevel2 ? 1 : 0) + (draft.exchange ? 1 : 0) + (draft.riskTiers.length > 0 ? 1 : 0) +
      (draft.altmanZone ? 1 : 0) + (draft.minFScore !== null ? 1 : 0);
    const riskCount =
      (draft.beneishFlag ? 1 : 0) + (ranges.minPd || ranges.maxPd ? 1 : 0) + (ranges.minRf || ranges.maxRf ? 1 : 0) +
      (draft.anomalyFlag !== null ? 1 : 0) + (draft.clusterId !== null ? 1 : 0);
    const profitCount =
      (ranges.minRoe || ranges.maxRoe ? 1 : 0) + (ranges.minRoa || ranges.maxRoa ? 1 : 0) +
      (ranges.minRevYoy || ranges.maxRevYoy ? 1 : 0) + (ranges.minDe || ranges.maxDe ? 1 : 0) +
      (ranges.minLiabAssets || ranges.maxLiabAssets ? 1 : 0) + (ranges.minCfo || ranges.maxCfo ? 1 : 0);
    const valuationCount =
      (ranges.minPe || ranges.maxPe ? 1 : 0) + (ranges.minPb || ranges.maxPb ? 1 : 0) + (ranges.minMcap || ranges.maxMcap ? 1 : 0);

    return [
      { key: "basic", label: "Cơ bản", badge: basicCount || undefined, testID: "s07-cat-basic" },
      { key: "risk", label: "Rủi ro & ML", badge: riskCount || undefined, testID: "s07-cat-risk" },
      { key: "profit", label: "Sinh lời & CF", badge: profitCount || undefined, testID: "s07-cat-profit" },
      { key: "valuation", label: "Định giá", badge: valuationCount || undefined, testID: "s07-cat-valuation" },
    ];
  }, [draft, ranges]);

  const sectionLabelStyle = [typography.scale.sectionTitle, { color: colors.ink.primary }];

  return (
    <ContinuitySheet
      testID="s07-filter-sheet"
      sheetRef={sheetRef}
      snapPoints={FILTER_SHEET_SNAP_POINTS}
      initialSnapIndex={1}
      onDismiss={syncDraftFromFilters}
      title="Bộ lọc đa tiêu chí"
      subtitle="Lọc toàn diện theo cơ bản, rủi ro ML, sinh lời/dòng tiền và định giá"
    >
      <View style={styles.container}>
        <View style={[styles.categoryBar, { paddingHorizontal: spacing[4], paddingVertical: spacing[2], borderBottomColor: colors.border.default, backgroundColor: colors.surface.surface }]}>
          <SegmentedTabs testID="s07-category-tabs" options={categoryTabs} value={category} onChange={setCategory} />
        </View>

        <ContinuitySheetScrollView
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{ paddingHorizontal: spacing[4], paddingTop: spacing[3], paddingBottom: spacing[6], gap: spacing[4] }}
        >
          {category === "basic" ? (
            <>
              <View style={{ gap: spacing[2] }}>
                <Text style={sectionLabelStyle}>Ngành ICB cấp 2</Text>
                <ScrollView horizontal keyboardShouldPersistTaps="handled" showsHorizontalScrollIndicator={false} contentContainerStyle={[styles.rowWrap, { gap: spacing[2] }]}>
                  <FilterChip testID="s07-sector-all" label="Tất cả ngành" selected={draft.icbCodeLevel2 === null} onPress={() => setDraft((c) => ({ ...c, icbCodeLevel2: null }))} />
                  {sectors.map((sec) => (
                    <FilterChip
                      key={sec.icb_code_level2}
                      testID={`s07-sector-${sec.icb_code_level2}`}
                      label={sanitizeTextVi(sec.icb_name_level2, sec.icb_code_level2)}
                      selected={draft.icbCodeLevel2 === sec.icb_code_level2}
                      onPress={() => setDraft((c) => ({ ...c, icbCodeLevel2: c.icbCodeLevel2 === sec.icb_code_level2 ? null : sec.icb_code_level2 }))}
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
                      selected={opt.key === "ALL" ? draft.exchange === null : draft.exchange === opt.key}
                      onPress={() => setDraft((c) => ({ ...c, exchange: opt.key === "ALL" ? null : opt.key }))}
                    />
                  ))}
                </View>
              </View>

              <View style={{ gap: spacing["1_5"] }}>
                <Text style={sectionLabelStyle}>{RISK_TIER_LEGAL_LABEL_VI}</Text>
                <View style={[styles.wrapContainer, { gap: spacing[2] }]}>
                  {RISK_TIERS.map((tier) => (
                    <FilterChip key={tier} testID={`s07-risk-${tier}`} label={tier} selected={draft.riskTiers.includes(tier)} onPress={() => toggleRiskTier(tier)} />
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
                      selected={opt.key === "ALL" ? draft.altmanZone === null : draft.altmanZone === opt.key}
                      onPress={() => setDraft((c) => ({ ...c, altmanZone: opt.key === "ALL" ? null : opt.key }))}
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
                      onPress={() => setDraft((c) => ({ ...c, minFScore: score }))}
                    />
                  ))}
                </View>
              </View>
            </>
          ) : category === "risk" ? (
            <>
              <View style={{ gap: spacing[2] }}>
                <Text style={sectionLabelStyle}>Cờ Beneish M-Score</Text>
                <View style={[styles.wrapContainer, { gap: spacing[2] }]}>
                  {BENEISH_OPTIONS.map((opt) => (
                    <FilterChip
                      key={opt.key}
                      testID={`s07-beneish-${opt.key}`}
                      label={opt.label}
                      selected={opt.key === "ALL" ? draft.beneishFlag === null : draft.beneishFlag === opt.key}
                      onPress={() => setDraft((c) => ({ ...c, beneishFlag: opt.key === "ALL" ? null : opt.key }))}
                    />
                  ))}
                </View>
              </View>
              {RISK_RANGE_FIELDS.map((cfg) => (
                <RangeFieldBlock key={cfg.minTestID} cfg={cfg} ranges={ranges} onSetRange={setRangeField} />
              ))}
              <View style={{ gap: spacing[2] }}>
                <Text style={sectionLabelStyle}>Ngoại lai thống kê (Isolation Forest)</Text>
                <View style={[styles.wrapContainer, { gap: spacing[2] }]}>
                  {ANOMALY_OPTIONS.map((opt) => (
                    <FilterChip
                      key={opt.key}
                      testID={`s07-anomaly-${opt.key}`}
                      label={opt.label}
                      selected={opt.key === "ALL" ? draft.anomalyFlag === null : draft.anomalyFlag === (opt.key === "true")}
                      onPress={() => setDraft((c) => ({ ...c, anomalyFlag: opt.key === "ALL" ? null : opt.key === "true" }))}
                    />
                  ))}
                </View>
              </View>
              <View style={{ gap: spacing[2] }}>
                <Text style={sectionLabelStyle}>Phân cụm đặc trưng tài chính</Text>
                <View style={[styles.wrapContainer, { gap: spacing[2] }]}>
                  {CLUSTER_OPTIONS.map((cid) => (
                    <FilterChip
                      key={cid === null ? "all" : String(cid)}
                      testID={cid === null ? "s07-cluster-all" : `s07-cluster-${cid}`}
                      label={cid === null ? "Tất cả" : `Cụm #${cid}`}
                      selected={draft.clusterId === cid}
                      onPress={() => setDraft((c) => ({ ...c, clusterId: cid }))}
                    />
                  ))}
                </View>
              </View>
            </>
          ) : category === "profit" ? (
            PROFIT_RANGE_FIELDS.map((cfg) => (
              <RangeFieldBlock key={cfg.minTestID} cfg={cfg} ranges={ranges} onSetRange={setRangeField} />
            ))
          ) : (
            VALUATION_RANGE_FIELDS.map((cfg) => (
              <RangeFieldBlock key={cfg.minTestID} cfg={cfg} ranges={ranges} onSetRange={setRangeField} />
            ))
          )}
        </ContinuitySheetScrollView>

        <View
          style={[
            styles.footerBar,
            { borderTopColor: colors.border.default, backgroundColor: colors.surface.surface, paddingHorizontal: spacing[4], paddingTop: spacing[3], paddingBottom: Math.max(spacing[3], insets.bottom + spacing[2]), gap: spacing[2] },
          ]}
        >
          <Button testID="s07-reset-btn" title="Đặt lại" variant="secondary" size="md" onPress={handleReset} style={styles.footerBtn} />
          <Button testID="s07-apply-btn" title="Áp dụng" variant="primary" size="md" onPress={handleApply} style={styles.footerBtn} />
        </View>
      </View>
    </ContinuitySheet>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  categoryBar: { borderBottomWidth: 1 },
  rowWrap: { flexDirection: "row", alignItems: "center" },
  wrapContainer: { flexDirection: "row", flexWrap: "wrap", alignItems: "center" },
  chip: { minHeight: 36, minWidth: 44, borderWidth: 1, alignItems: "center", justifyContent: "center" },
  rangeRow: { flexDirection: "row", alignItems: "center" },
  rangeCol: { flex: 1, minWidth: 0 },
  numInput: { minHeight: 44, borderWidth: 1, borderCurve: "continuous" },
  footerBar: { flexDirection: "row", alignItems: "center", borderTopWidth: 1 },
  footerBtn: { flex: 1 },
});
