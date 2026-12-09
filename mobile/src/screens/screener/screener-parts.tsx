import React, { useContext, useState } from "react";
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from "react-native";
import { QueryClientContext } from "@tanstack/react-query";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import {
  DEFAULT_SCREENER_FILTERS,
  SCREENER_SORT_OPTIONS,
  hydrateScreenerFiltersFromSavedJson,
  serializeScreenerFiltersToSavedJson,
  type ScreenerFiltersState,
  type ScreenerItem,
  type ScreenerSortBy,
  type ScreenerSortDir,
} from "@/api/queries/screener";
import {
  summarizeSavedScreenFilters,
  useCreateSavedScreenMutation,
  useDeleteSavedScreenMutation,
  useSavedScreensQuery,
} from "@/api/queries/workspace";
import { useSession, type SessionContextValue } from "@/auth/session-provider";
import { formatNegativeEquityLabel, sanitizeTextVi } from "@/compliance/legal";
import { formatMarketPbValueVi } from "@/screens/company/company-dossier-utils";
import {
  Button,
  CheckMarkIcon,
  CloseIcon,
  ContinuitySheet,
  ContinuitySheetScrollView,
  ContinuitySheetTextInput,
  LegalFooter,
  type ContinuitySheetRef,
  type PinnedTableColumn,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentVi,
  formatVndBillionsVi,
  formatVndPerShareVi,
} from "@/utils/format-vn";
import { triggerFilterToggleHaptic, triggerPrimaryActionHaptic } from "@/utils/haptics";

export const MAX_COMPARE_TICKERS = 5;
export const MIN_COMPARE_TICKERS = 2;

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };
const PRESET_SHEET_SNAP_POINTS: (string | number)[] = ["58%", "92%"];
const SORT_SHEET_SNAP_POINTS: (string | number)[] = ["58%", "88%"];

function useOptionalSessionSafe(): SessionContextValue | null {
  try {
    return useSession();
  } catch {
    return null;
  }
}

export type ScreenerTableColumnGroup = "risk" | "valuation" | "profitability" | "cashflow" | "all";

export const SCREENER_TABLE_COLUMN_GROUP_OPTIONS: readonly TabOption<ScreenerTableColumnGroup>[] = [
  { key: "risk", label: "Rủi ro", testID: "s06-col-group-risk" },
  { key: "valuation", label: "Định giá", testID: "s06-col-group-valuation" },
  { key: "profitability", label: "Sinh lời", testID: "s06-col-group-profitability" },
  { key: "cashflow", label: "Dòng tiền", testID: "s06-col-group-cashflow" },
  { key: "all", label: "Tất cả", testID: "s06-col-group-all" },
];

export function formatRoeTableCell(item: ScreenerItem): string {
  const negLabel = formatNegativeEquityLabel(item.roe_total_flag);
  if (negLabel) return negLabel;
  return typeof item.roe_total === "number" && Number.isFinite(item.roe_total)
    ? formatPercentVi(item.roe_total)
    : "—";
}

const fmtFScore = (score: number | null | undefined): string =>
  typeof score === "number" && Number.isFinite(score) ? `${formatIntegerVi(score)}/9` : "—";

const COLS: Record<string, PinnedTableColumn<ScreenerItem>> = {
  pd: { key: "calibrated_distress_prob", label: "1Y PD", minWidth: 74, sortable: true, renderCell: (r) => formatPercentVi(r.calibrated_distress_prob) },
  altman: { key: "altman_z_double_prime", label: "Z″", minWidth: 72, sortable: true, renderCell: (r) => formatNumberVi(r.altman_z_double_prime, 2) },
  beneish: { key: "beneish_m8_score", label: "M-Score", minWidth: 76, sortable: true, renderCell: (r) => formatNumberVi(r.beneish_m8_score, 2) },
  fscore: { key: "piotroski_f_score", label: "F-Score", minWidth: 74, sortable: true, renderCell: (r) => fmtFScore(r.piotroski_f_score) },
  redFlags: { key: "red_flag_count", label: "Cờ đỏ", minWidth: 72, sortable: true, renderCell: (r) => formatIntegerVi(r.red_flag_count) },
  riskPct: {
    key: "risk_market_percentile",
    label: "Vị thế %",
    minWidth: 80,
    sortable: false,
    renderCell: (r) =>
      typeof r.risk_market_percentile === "number" && Number.isFinite(r.risk_market_percentile)
        ? formatPercentVi(r.risk_market_percentile, { decimals: 0, alreadyPercent: true })
        : "—",
  },
  roe: { key: "roe_total", label: "ROE", minWidth: 108, sortable: true, renderCell: (r) => formatRoeTableCell(r) },
  roa: { key: "roa", label: "ROA", minWidth: 76, sortable: true, renderCell: (r) => formatPercentVi(r.roa) },
  ebit: { key: "ebit_margin", label: "Biên EBIT", minWidth: 84, sortable: true, renderCell: (r) => formatPercentVi(r.ebit_margin) },
  revYoy: { key: "revenue_growth_yoy", label: "TT DT YoY", minWidth: 88, sortable: true, renderCell: (r) => formatPercentVi(r.revenue_growth_yoy, { signed: true }) },
  de: { key: "debt_to_equity", label: "Nợ/VCSH", minWidth: 82, sortable: true, renderCell: (r) => formatMultipleVi(r.debt_to_equity, 2) },
  liabAssets: { key: "liabilities_to_assets", label: "Nợ/TS", minWidth: 76, sortable: true, renderCell: (r) => formatPercentVi(r.liabilities_to_assets) },
  intCov: { key: "interest_coverage", label: "Trả lãi", minWidth: 76, sortable: true, renderCell: (r) => formatMultipleVi(r.interest_coverage, 1) },
  cfo: { key: "cfo_ttm", label: "CFO TTM", minWidth: 92, sortable: true, renderCell: (r) => formatVndBillionsVi(r.cfo_ttm, { decimals: 0, withUnit: true }) },
  ocfLiab: { key: "ocf_to_total_liabilities", label: "OCF/Nợ", minWidth: 78, sortable: true, renderCell: (r) => formatMultipleVi(r.ocf_to_total_liabilities, 2) },
  accruals: { key: "accruals_to_assets", label: "Dồn tích", minWidth: 82, sortable: false, renderCell: (r) => formatPercentVi(r.accruals_to_assets) },
  pe: { key: "pe_ttm", label: "P/E", minWidth: 74, sortable: true, renderCell: (r) => formatMultipleVi(r.pe_ttm, 1) },
  pb: { key: "pb_ratio", label: "P/B", minWidth: 74, sortable: true, renderCell: (r) => formatMarketPbValueVi(r.pb_ratio, r.pb_flag) },
  eps: { key: "eps_ttm_estimated", label: "EPS TTM", minWidth: 88, sortable: true, renderCell: (r) => formatVndPerShareVi(r.eps_ttm_estimated) },
  mcap: { key: "market_cap_vnd", label: "Vốn hóa", minWidth: 94, sortable: true, renderCell: (r) => formatVndBillionsVi(r.market_cap_vnd, { decimals: 0, withUnit: true }) },
};

export const SCREENER_TABLE_COLUMNS: readonly PinnedTableColumn<ScreenerItem>[] = [
  COLS.pd, COLS.altman, COLS.beneish, COLS.fscore, COLS.roe, COLS.de, COLS.redFlags,
];

export function getScreenerTableColumnsForGroup(
  group: ScreenerTableColumnGroup,
): readonly PinnedTableColumn<ScreenerItem>[] {
  switch (group) {
    case "risk":
      return [COLS.pd, COLS.altman, COLS.beneish, COLS.fscore, COLS.redFlags, COLS.riskPct];
    case "valuation":
      return [COLS.pe, COLS.pb, COLS.mcap, COLS.eps, COLS.roe, COLS.pd];
    case "profitability":
      return [COLS.roe, COLS.roa, COLS.ebit, COLS.revYoy, COLS.eps, COLS.fscore];
    case "cashflow":
      return [COLS.cfo, COLS.ocfLiab, COLS.de, COLS.liabAssets, COLS.intCov, COLS.accruals];
    default:
      return [
        COLS.pd, COLS.altman, COLS.beneish, COLS.fscore, COLS.redFlags,
        COLS.roe, COLS.roa, COLS.ebit, COLS.revYoy, COLS.de,
        COLS.liabAssets, COLS.cfo, COLS.ocfLiab, COLS.pe, COLS.pb, COLS.mcap,
      ];
  }
}

export interface BuiltinScreenerPreset {
  readonly id: string;
  readonly testID: string;
  readonly name: string;
  readonly description: string;
  readonly filters: ScreenerFiltersState;
}

export const BUILTIN_SCREENER_PRESETS: readonly BuiltinScreenerPreset[] = [
  {
    id: "preset-high-risk",
    testID: "s06-preset-high-risk",
    name: "Rủi ro cao R4–R5",
    description: "Doanh nghiệp thuộc nhóm R4–R5, xếp theo xác suất kiệt quệ 1Y giảm dần.",
    filters: { ...DEFAULT_SCREENER_FILTERS, riskTiers: ["R4", "R5"], sortBy: "calibrated_distress_prob", sortDir: "desc" },
  },
  {
    id: "preset-cashflow",
    testID: "s06-preset-cashflow",
    name: "Cảnh báo dòng tiền",
    description: "Phát sinh từ 2 cờ đỏ trở lên, xếp theo đòn bẩy Nợ/VCSH cao nhất.",
    filters: { ...DEFAULT_SCREENER_FILTERS, minRedFlags: 2, sortBy: "debt_to_equity", sortDir: "desc" },
  },
  {
    id: "preset-healthy",
    testID: "s06-preset-healthy",
    name: "Nền tảng vững · An toàn",
    description: "Vùng an toàn Altman (Z″ ≥ 2,6), F-Score ≥ 6/9, tối đa 1 cờ đỏ, xếp theo ROE.",
    filters: {
      ...DEFAULT_SCREENER_FILTERS,
      altmanZone: "SAFE_ZONE",
      minFScore: 6,
      maxRedFlags: 1,
      sortBy: "roe_total",
      sortDir: "desc",
    },
  },
];

export interface ScreenerListFooterProps {
  readonly itemsCount: number;
  readonly totalCount: number;
  readonly hasNextPage: boolean;
  readonly isFetchingNextPage: boolean;
  readonly isFetchNextPageError?: boolean;
  readonly bottomSpacer: number;
  readonly onLoadMore: () => void;
}

export function ScreenerListFooter({
  itemsCount,
  totalCount,
  hasNextPage,
  isFetchingNextPage,
  isFetchNextPageError = false,
  bottomSpacer,
  onLoadMore,
}: ScreenerListFooterProps): React.ReactElement {
  const { colors, spacing, typography } = useTheme();
  return (
    <View style={{ paddingTop: spacing[3], paddingBottom: bottomSpacer, gap: spacing[3] }}>
      <View style={[styles.paginationBox, { gap: spacing[2] }]}>
        <Text style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, textAlign: "center" }]}>
          {`Đang hiển thị ${formatIntegerVi(itemsCount)} / ${formatIntegerVi(totalCount)} doanh nghiệp`}
        </Text>

        {isFetchingNextPage ? (
          <View style={[styles.loadingMoreRow, { gap: spacing[2] }]}>
            <ActivityIndicator size="small" color={colors.brand.accentInk} />
            <Text style={[typography.scale.caption, { color: colors.ink.muted }]}>
              Đang tải thêm 100 doanh nghiệp...
            </Text>
          </View>
        ) : isFetchNextPageError ? (
          <View style={[styles.retryMoreRow, { gap: spacing[2] }]}>
            <Text testID="s06-load-more-error" style={[typography.scale.caption, { color: colors.risk.high, textAlign: "center" }]}>
              Không thể tải trang tiếp theo. Vui lòng thử lại.
            </Text>
            <Button testID="s06-load-more-retry-btn" title="Thử tải tiếp" variant="secondary" size="sm" onPress={onLoadMore} />
          </View>
        ) : hasNextPage ? (
          <Button testID="s06-load-more-btn" title="Tải thêm 100 doanh nghiệp" variant="secondary" size="sm" onPress={onLoadMore} />
        ) : null}
      </View>
      <LegalFooter />
    </View>
  );
}

export interface ScreenerCompareBarProps {
  readonly selectedTickers: readonly string[];
  readonly gutter: number;
  readonly onClear: () => void;
  readonly onCompare: () => void;
}

export function ScreenerCompareBar({
  selectedTickers,
  gutter,
  onClear,
  onCompare,
}: ScreenerCompareBarProps): React.ReactElement {
  const { colors, radius, spacing, typography, zIndex } = useTheme();
  return (
    <View
      testID="s06-compare-bar"
      style={[styles.compareBarWrap, { paddingHorizontal: gutter, paddingBottom: spacing[2], zIndex: zIndex.floatingCompareBar }]}
    >
      <View
        style={[
          styles.compareBarCard,
          { backgroundColor: colors.surface.surface, borderColor: colors.brand.accentInk, borderRadius: radius.lg, paddingHorizontal: spacing[3], paddingVertical: spacing[2], gap: spacing[2] },
        ]}
      >
        <View style={styles.compareTextCol}>
          <Text numberOfLines={1} style={[TABULAR_NUMS_STYLE, typography.scale.label, { color: colors.ink.primary, fontWeight: "700" }]}>
            {`So sánh ${selectedTickers.length}/${MAX_COMPARE_TICKERS} mã`}
          </Text>
          <Text numberOfLines={1} style={[TABULAR_NUMS_STYLE, typography.scale.caption, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary }]}>
            {selectedTickers.join(", ")}
          </Text>
        </View>
        <Pressable
          onPress={onClear}
          hitSlop={6}
          accessibilityRole="button"
          accessibilityLabel="Bỏ chọn so sánh"
          style={styles.clearCompareBtn}
        >
          <Text style={[typography.scale.caption, { color: colors.ink.muted, fontWeight: "600" }]}>Bỏ chọn</Text>
        </Pressable>
        <Button testID="s06-compare-go-btn" title={`So sánh (${selectedTickers.length})`} size="sm" variant="primary" onPress={onCompare} />
      </View>
    </View>
  );
}

function AuthenticatedSavedScreensBlock({
  currentFilters,
  onApplyFilters,
  onFeedback,
}: {
  readonly currentFilters: ScreenerFiltersState;
  readonly onApplyFilters: (next: ScreenerFiltersState) => void;
  readonly onFeedback: (message: string, tone: "success" | "info" | "error") => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [nameDraft, setNameDraft] = useState("");
  const savedScreensQuery = useSavedScreensQuery();
  const createMutation = useCreateSavedScreenMutation();
  const deleteMutation = useDeleteSavedScreenMutation();
  const savedScreens = savedScreensQuery.data?.screens ?? [];

  const handleSave = () => {
    const trimmed = nameDraft.trim();
    if (!trimmed) {
      onFeedback("Vui lòng nhập tên bộ lọc cần lưu.", "info");
      return;
    }
    void triggerPrimaryActionHaptic();
    createMutation.mutate(
      { name: trimmed, filters_json: serializeScreenerFiltersToSavedJson(currentFilters) },
      {
        onSuccess: () => {
          setNameDraft("");
          onFeedback(`Đã lưu bộ lọc "${trimmed}".`, "success");
        },
        onError: () => onFeedback("Không thể lưu bộ lọc lúc này.", "error"),
      },
    );
  };

  return (
    <View style={{ gap: spacing[2] }}>
      <Text style={[typography.scale.sectionTitle, { color: colors.ink.primary }]}>Lưu bộ lọc hiện tại</Text>
      <View style={[styles.saveFormRow, { gap: spacing[2] }]}>
        <ContinuitySheetTextInput
          testID="s06-save-screen-input"
          value={nameDraft}
          onChangeText={setNameDraft}
          maxLength={60}
          placeholder="VD: Thép đòn bẩy thấp, P/E < 12..."
          placeholderTextColor={colors.ink.subtle}
          accessibilityLabel="Tên bộ lọc muốn lưu"
          style={[styles.saveInput, typography.scale.bodyCompact, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.strong, borderRadius: radius.md, color: colors.ink.primary, paddingHorizontal: spacing[3] }]}
        />
        <Button testID="s06-save-screen-submit-btn" title="Lưu" variant="primary" size="sm" loading={createMutation.isPending} onPress={handleSave} />
      </View>

      <Text style={[typography.scale.sectionTitle, { color: colors.ink.primary, marginTop: spacing[2] }]}>
        {`Bộ lọc đã lưu (${formatIntegerVi(savedScreens.length)})`}
      </Text>

      {savedScreensQuery.isLoading ? (
        <ActivityIndicator size="small" color={colors.brand.accentInk} />
      ) : savedScreens.length === 0 ? (
        <Text style={[typography.scale.bodyCompact, { color: colors.ink.muted }]}>
          Chưa có bộ lọc cá nhân nào được lưu.
        </Text>
      ) : (
        <View style={[styles.insetList, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.md }]}>
          {savedScreens.map((screen, idx) => {
            const summaryTags = summarizeSavedScreenFilters(screen.filters_json ?? {});
            return (
              <View
                key={screen.screen_id}
                testID={`s06-saved-screen-${screen.screen_id}`}
                style={[styles.savedItemRow, { borderTopWidth: idx === 0 ? 0 : StyleSheet.hairlineWidth, borderTopColor: colors.border.default, paddingHorizontal: spacing[3], paddingVertical: spacing["2_5"], gap: spacing[2] }]}
              >
                <Pressable
                  testID={`s06-saved-screen-apply-${screen.screen_id}`}
                  onPress={() => {
                    void triggerFilterToggleHaptic();
                    onApplyFilters(hydrateScreenerFiltersFromSavedJson(screen.filters_json));
                  }}
                  accessibilityRole="button"
                  accessibilityLabel={`Áp dụng bộ lọc đã lưu ${screen.name}`}
                  style={styles.savedItemBody}
                >
                  <Text numberOfLines={1} style={[typography.scale.cardTitle, { color: colors.ink.primary }]}>
                    {sanitizeTextVi(screen.name, "Bộ lọc cá nhân")}
                  </Text>
                  {summaryTags.length > 0 ? (
                    <Text numberOfLines={1} style={[typography.scale.caption, { color: colors.ink.subtle }]}>
                      {summaryTags.join(" · ")}
                    </Text>
                  ) : null}
                </Pressable>
                <Pressable
                  testID={`s06-saved-screen-delete-${screen.screen_id}`}
                  disabled={deleteMutation.isPending}
                  onPress={() => {
                    void triggerFilterToggleHaptic();
                    deleteMutation.mutate(screen.screen_id);
                  }}
                  hitSlop={8}
                  accessibilityRole="button"
                  accessibilityLabel={`Xóa bộ lọc đã lưu ${screen.name}`}
                  style={({ pressed }) => [styles.deleteIconBtn, { borderRadius: radius.sm, backgroundColor: pressed ? colors.risk.highSoft : "transparent" }]}
                >
                  <CloseIcon size={15} color={colors.ink.muted} />
                </Pressable>
              </View>
            );
          })}
        </View>
      )}
    </View>
  );
}

export interface ScreenerPresetsSheetProps {
  readonly sheetRef: React.RefObject<ContinuitySheetRef | null>;
  readonly currentFilters: ScreenerFiltersState;
  readonly onApplyFilters: (next: ScreenerFiltersState) => void;
  readonly onFeedback: (message: string, tone: "success" | "info" | "error") => void;
}

export function ScreenerPresetsSheet({
  sheetRef,
  currentFilters,
  onApplyFilters,
  onFeedback,
}: ScreenerPresetsSheetProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const queryClient = useContext(QueryClientContext);
  const session = useOptionalSessionSafe();
  const canUseCloudSavedScreens = Boolean(queryClient) && session?.status === "authenticated";

  const handleApplyAndClose = (next: ScreenerFiltersState) => {
    onApplyFilters(next);
    sheetRef.current?.dismiss();
  };

  return (
    <ContinuitySheet
      testID="s06-presets-sheet"
      sheetRef={sheetRef}
      snapPoints={PRESET_SHEET_SNAP_POINTS}
      initialSnapIndex={0}
      title="Bộ lọc mẫu & Đã lưu"
      subtitle="Áp dụng nhanh bộ tiêu chí chuẩn hoặc lưu cấu hình sàng lọc cá nhân"
    >
      <ContinuitySheetScrollView
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ paddingHorizontal: spacing[4], paddingTop: spacing[3], paddingBottom: Math.max(spacing[6], insets.bottom + spacing[4]), gap: spacing[4] }}
      >
        <View style={{ gap: spacing[2] }}>
          <Text style={[typography.scale.sectionTitle, { color: colors.ink.primary }]}>Bộ lọc nhanh (1 chạm)</Text>
          <View style={[styles.insetList, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.md }]}>
            {BUILTIN_SCREENER_PRESETS.map((preset, idx) => (
              <Pressable
                key={preset.id}
                testID={preset.testID}
                onPress={() => {
                  void triggerPrimaryActionHaptic();
                  handleApplyAndClose(preset.filters);
                }}
                accessibilityRole="button"
                accessibilityLabel={`Áp dụng bộ lọc mẫu ${preset.name}`}
                style={({ pressed }) => [
                  styles.presetRow,
                  { borderTopWidth: idx === 0 ? 0 : StyleSheet.hairlineWidth, borderTopColor: colors.border.default, backgroundColor: pressed ? colors.surface.surfaceHover : "transparent", paddingHorizontal: spacing[3], paddingVertical: spacing["2_5"] },
                ]}
              >
                <Text style={[typography.scale.cardTitle, { color: colors.ink.primary, fontWeight: "700" }]}>
                  {preset.name}
                </Text>
                <Text style={[typography.scale.caption, { color: colors.ink.muted, marginTop: 2 }]}>
                  {preset.description}
                </Text>
              </Pressable>
            ))}
          </View>
        </View>

        {canUseCloudSavedScreens ? (
          <AuthenticatedSavedScreensBlock currentFilters={currentFilters} onApplyFilters={handleApplyAndClose} onFeedback={onFeedback} />
        ) : (
          <View style={[styles.guestHintBox, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing[3] }]}>
            <Text style={[typography.scale.bodyCompact, { color: colors.ink.muted }]}>
              Đăng nhập tài khoản FinIntel để lưu bộ lọc cá nhân và đồng bộ giữa Web và Mobile.
            </Text>
          </View>
        )}
      </ContinuitySheetScrollView>
    </ContinuitySheet>
  );
}

export interface ScreenerSortSheetProps {
  readonly sheetRef: React.RefObject<ContinuitySheetRef | null>;
  readonly sortBy: ScreenerSortBy;
  readonly sortDir: ScreenerSortDir;
  readonly onSelectSort: (sortBy: ScreenerSortBy, sortDir?: ScreenerSortDir) => void;
}

export function ScreenerSortSheet({
  sheetRef,
  sortBy,
  sortDir,
  onSelectSort,
}: ScreenerSortSheetProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;

  return (
    <ContinuitySheet
      testID="s06-sort-sheet"
      sheetRef={sheetRef}
      snapPoints={SORT_SHEET_SNAP_POINTS}
      initialSnapIndex={0}
      title="Sắp xếp kết quả"
      subtitle="Chọn 1 trong 20 chỉ tiêu định lượng và chiều sắp xếp"
    >
      <ContinuitySheetScrollView
        contentContainerStyle={{ paddingHorizontal: spacing[4], paddingTop: spacing[3], paddingBottom: Math.max(spacing[6], insets.bottom + spacing[4]), gap: spacing[3] }}
      >
        <View style={[styles.dirRow, { gap: spacing[2] }]}>
          {(
            [
              { dir: "desc", label: "Giảm dần ↓", testId: "s06-sort-dir-desc" },
              { dir: "asc", label: "Tăng dần ↑", testId: "s06-sort-dir-asc" },
            ] as const
          ).map((item) => {
            const selected = sortDir === item.dir;
            return (
              <Pressable
                key={item.dir}
                testID={item.testId}
                onPress={() => {
                  void triggerFilterToggleHaptic();
                  onSelectSort(sortBy, item.dir);
                }}
                accessibilityRole="button"
                accessibilityLabel={`Chiều sắp xếp ${item.label}`}
                accessibilityState={{ selected }}
                style={({ pressed }) => [
                  styles.dirBtn,
                  { backgroundColor: selected ? colors.brand.accentSoft : pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted, borderColor: selected ? colors.brand.accentInk : colors.border.default, borderRadius: radius.md },
                ]}
              >
                <Text style={[typography.scale.label, { color: selected ? colors.brand.accentInk : colors.ink.primary, fontWeight: selected ? "700" : "600" }]}>
                  {item.label}
                </Text>
              </Pressable>
            );
          })}
        </View>

        <View style={[styles.insetList, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.md }]}>
          {SCREENER_SORT_OPTIONS.map((opt, idx) => {
            const selected = opt.key === sortBy;
            return (
              <Pressable
                key={opt.key}
                testID={`s06-sort-option-${opt.key}`}
                onPress={() => {
                  void triggerFilterToggleHaptic();
                  onSelectSort(opt.key, sortDir);
                  sheetRef.current?.dismiss();
                }}
                accessibilityRole="button"
                accessibilityLabel={`Sắp xếp theo ${opt.label}`}
                accessibilityState={{ selected }}
                style={({ pressed }) => [
                  styles.sortOptionRow,
                  { borderTopWidth: idx === 0 ? 0 : StyleSheet.hairlineWidth, borderTopColor: colors.border.default, backgroundColor: pressed ? colors.surface.surfaceHover : selected ? colors.brand.accentSoft : "transparent", paddingHorizontal: spacing[3] },
                ]}
              >
                <Text style={[typography.scale.bodyCompact, { color: selected ? colors.brand.accentInk : colors.ink.primary, fontWeight: selected ? "700" : "500", flex: 1 }]}>
                  {opt.label}
                </Text>
                {selected ? <CheckMarkIcon size={16} color={colors.brand.accentInk} /> : null}
              </Pressable>
            );
          })}
        </View>
      </ContinuitySheetScrollView>
    </ContinuitySheet>
  );
}

const styles = StyleSheet.create({
  paginationBox: { alignItems: "center" },
  loadingMoreRow: { flexDirection: "row", alignItems: "center", justifyContent: "center" },
  retryMoreRow: { alignItems: "center", justifyContent: "center" },
  compareBarWrap: { position: "absolute", left: 0, right: 0, bottom: 0 },
  compareBarCard: { borderWidth: 1.5, borderCurve: "continuous", flexDirection: "row", alignItems: "center" },
  compareTextCol: { flex: 1, minWidth: 0 },
  clearCompareBtn: { minHeight: 44, justifyContent: "center", paddingHorizontal: 6 },
  insetList: { borderWidth: 1, borderCurve: "continuous", overflow: "hidden" },
  presetRow: { minHeight: 54, justifyContent: "center" },
  saveFormRow: { flexDirection: "row", alignItems: "center" },
  saveInput: { flex: 1, minWidth: 0, minHeight: 42, borderWidth: 1, borderCurve: "continuous" },
  savedItemRow: { flexDirection: "row", alignItems: "center", minHeight: 52 },
  savedItemBody: { flex: 1, minWidth: 0, justifyContent: "center" },
  deleteIconBtn: { width: 36, height: 36, alignItems: "center", justifyContent: "center" },
  guestHintBox: { borderWidth: 1, borderCurve: "continuous" },
  dirRow: { flexDirection: "row", alignItems: "center" },
  dirBtn: { flex: 1, minHeight: 40, borderWidth: 1, borderCurve: "continuous", alignItems: "center", justifyContent: "center" },
  sortOptionRow: { minHeight: 46, flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
});
