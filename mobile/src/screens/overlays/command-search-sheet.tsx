import React, { useCallback, useContext, useDeferredValue, useEffect, useMemo, useState } from "react";
import { Platform, Pressable, StyleSheet, Text, View, type TextStyle } from "react-native";
import { useRouter, type Href } from "expo-router";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { useIssuerSearchQuery, type IssuerItem } from "@/api/queries/meta-and-issuers";
import { useOptionalSession } from "@/auth/session-provider";
import {
  ChevronRightIcon,
  CloseIcon,
  CompanyIcon,
  ContinuitySheet,
  ContinuitySheetScrollView,
  ContinuitySheetTextInput,
  EmptyState,
  ErrorRetry,
  SearchIcon,
  SkeletonShimmer,
} from "@/components";
import { useGlobalContext } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, normalizeSearchText } from "@/utils/format-vn";
import { triggerTabSwitchHaptic } from "@/utils/haptics";
import { useOverlayController } from "./overlay-provider";

export interface FinIntelModuleShortcut {
  readonly id: string;
  readonly label: string;
  readonly subtitle: string;
  readonly getRoute: (lastTicker: string) => string;
}

export const FININTEL_MODULE_SHORTCUTS: readonly FinIntelModuleShortcut[] = [
  {
    id: "overview",
    label: "Tổng quan",
    subtitle: "Bản đồ nhiệt ngành & biến động",
    getRoute: () => "/",
  },
  {
    id: "screener",
    label: "Sàng lọc DN",
    subtitle: "Bộ lọc đa tiêu chí & bảng chỉ số",
    getRoute: () => "/(tabs)/screener",
  },
  {
    id: "company",
    label: "Hồ sơ DN",
    subtitle: "6 tab phân tích & Tear-Sheet",
    getRoute: (lastTicker) => `/companies/${encodeURIComponent(lastTicker)}`,
  },
  {
    id: "watchlist",
    label: "Theo dõi",
    subtitle: "Watchlist & ghi chú phân tích",
    getRoute: () => "/(tabs)/watchlist",
  },
  {
    id: "alerts",
    label: "Cảnh báo",
    subtitle: "Hộp thư cảnh báo & kênh nhận",
    getRoute: () => "/alerts",
  },
  {
    id: "compare",
    label: "So sánh DN",
    subtitle: "So sánh tối đa 5 mã theo quỹ đạo",
    getRoute: () => "/compare",
  },
  {
    id: "stress-test",
    label: "Stress-Test",
    subtitle: "Mô phỏng sốc lãi suất & doanh thu",
    getRoute: () => "/stress-test",
  },
  {
    id: "private-scoring",
    label: "DN Tư nhân",
    subtitle: "Tải lên BCTC .xlsx & kiểm tra QG1",
    getRoute: () => "/private-scoring",
  },
  {
    id: "methodology",
    label: "Phương pháp",
    subtitle: "Từ điển tỷ số, cờ đỏ & kiểm định",
    getRoute: () => "/methodology",
  },
  {
    id: "developers",
    label: "API Keys",
    subtitle: "Open API Keys & B2B Webhooks",
    getRoute: () => "/developers",
  },
  {
    id: "profile",
    label: "Tài khoản",
    subtitle: "Phiên đăng nhập, bảo mật & quyền dữ liệu",
    getRoute: () => "/profile",
  },
] as const;

export const OPS_QA_MODULE_SHORTCUT: FinIntelModuleShortcut = {
  id: "ops-qa",
  label: "Ops QA",
  subtitle: "Hàng đợi QA, cách ly dữ liệu & thẩm định HITL",
  getRoute: () => "/ops/qa",
};

const FINANCIAL_INSTITUTION_TICKERS = new Set<string>([
  "VCB",
  "BID",
  "CTG",
  "TCB",
  "MBB",
  "ACB",
  "VPB",
  "STB",
  "HDB",
  "TPB",
  "SHB",
  "LPB",
  "VIB",
  "MSB",
  "OCB",
  "EIB",
  "SSB",
  "BAB",
  "NAB",
  "ABB",
  "NVB",
  "PGB",
  "SGB",
  "VAB",
  "SSI",
  "VND",
  "VCI",
  "HCM",
  "SHS",
  "MBS",
  "FTS",
  "BSI",
  "AGR",
  "CTS",
  "ORS",
  "VIX",
  "BVS",
  "BVH",
  "BMI",
  "PVI",
  "MIG",
  "BIC",
  "PTI",
  "VNR",
]);

const SEARCH_DEBOUNCE_MS = 200;
const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

function rankMatchedIssuers(
  items: readonly IssuerItem[],
  normQuery: string,
): IssuerItem[] {
  if (!normQuery) {
    return items.slice(0, 20);
  }
  const exact: IssuerItem[] = [];
  const prefix: IssuerItem[] = [];
  const substring: IssuerItem[] = [];

  for (const item of items) {
    const tNorm = normalizeSearchText(item.ticker);
    const nNorm = normalizeSearchText(item.company_name_vn ?? "");
    const i2Norm = normalizeSearchText(item.icb_name_level2 ?? "");
    const i3Norm = normalizeSearchText(item.icb_name_level3 ?? "");
    if (tNorm === normQuery) {
      exact.push(item);
    } else if (tNorm.startsWith(normQuery)) {
      prefix.push(item);
    } else if (
      tNorm.includes(normQuery) ||
      nNorm.includes(normQuery) ||
      i2Norm.includes(normQuery) ||
      i3Norm.includes(normQuery)
    ) {
      substring.push(item);
    }
  }
  return [...exact, ...prefix, ...substring].slice(0, 20);
}

export function CommandSearchSheet(): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { lastTicker, setLastTicker } = useGlobalContext();
  const session = useOptionalSession();
  const isInternalOps =
    session?.status === "authenticated" && session.user?.role === "INTERNAL_OPS";
  const availableShortcuts = useMemo<readonly FinIntelModuleShortcut[]>(
    () =>
      isInternalOps
        ? [...FININTEL_MODULE_SHORTCUTS, OPS_QA_MODULE_SHORTCUT]
        : FININTEL_MODULE_SHORTCUTS,
    [isInternalOps],
  );
  const {
    searchSheetRef,
    isSearchOpen,
    closeCommandSearch,
    handleSearchDismiss,
    recentTickers,
    recordRecentTicker,
  } = useOverlayController();

  const [inputValue, setInputValue] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [isSearchFocused, setIsSearchFocused] = useState(false);

  const webInputOutlineStyle = useMemo(
    () =>
      Platform.OS === "web"
        ? ({ outlineStyle: "none" } as unknown as TextStyle)
        : undefined,
    [],
  );

  useEffect(() => {
    const trimmed = inputValue.trim();
    const timer = setTimeout(() => {
      setDebouncedQuery(trimmed);
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [inputValue]);

  const handleSheetDismiss = useCallback(() => {
    setInputValue("");
    setDebouncedQuery("");
    setIsSearchFocused(false);
    handleSearchDismiss();
  }, [handleSearchDismiss]);

  const issuersQuery = useIssuerSearchQuery(debouncedQuery, {
    enabled: isSearchOpen,
  });

  const deferredInputValue = useDeferredValue(inputValue);
  const normQuery = useMemo(() => normalizeSearchText(deferredInputValue), [deferredInputValue]);

  const matchedShortcuts = useMemo(() => {
    if (!normQuery) return availableShortcuts;
    return availableShortcuts.filter((mod) =>
      normalizeSearchText(`${mod.label} ${mod.subtitle}`).includes(normQuery),
    );
  }, [availableShortcuts, normQuery]);

  const matchedIssuers = useMemo(
    () => rankMatchedIssuers(issuersQuery.data?.items ?? [], normQuery),
    [issuersQuery.data?.items, normQuery],
  );

  const handleSelectTicker = useCallback(
    (ticker: string) => {
      const clean = ticker.trim().toUpperCase();
      if (!clean) return;
      void triggerTabSwitchHaptic();
      setLastTicker(clean);
      recordRecentTicker(clean);
      setInputValue("");
      setDebouncedQuery("");
      closeCommandSearch();
      router.push(`/companies/${encodeURIComponent(clean)}` as Href);
    },
    [closeCommandSearch, recordRecentTicker, router, setLastTicker],
  );

  const handleSelectModule = useCallback(
    (shortcut: FinIntelModuleShortcut) => {
      void triggerTabSwitchHaptic();
      const targetRoute = shortcut.getRoute(lastTicker);
      setInputValue("");
      setDebouncedQuery("");
      closeCommandSearch();
      router.push(targetRoute as Href);
    },
    [closeCommandSearch, lastTicker, router],
  );

  const upperQuery = inputValue.trim().toUpperCase();
  const isFinancialInstitution = FINANCIAL_INSTITUTION_TICKERS.has(upperQuery);
  const isDebouncing = inputValue.trim() !== debouncedQuery;
  const isSearchingIssuers =
    isDebouncing ||
    issuersQuery.isLoading ||
    (issuersQuery.isFetching && normQuery.length > 0 && matchedIssuers.length === 0);
  const showEmptyIssuers =
    !isDebouncing &&
    !issuersQuery.isFetching &&
    !issuersQuery.isError &&
    matchedIssuers.length === 0;
  const maxScale = typography.numericRules.dynamicType.chromeMaxScale;

  return (
    <ContinuitySheet
      testID="o02-command-sheet"
      sheetRef={searchSheetRef}
      initialSnapIndex={2}
      keyboardBehavior="interactive"
      onDismiss={handleSheetDismiss}
      title="Tìm kiếm & Lệnh nhanh"
      subtitle={`Tra cứu mã niêm yết hoặc mở nhanh ${availableShortcuts.length} phân hệ FinIntel`}
    >
      <View
        style={[
          styles.searchBarWrap,
          {
            paddingHorizontal: spacing[4],
            paddingVertical: spacing[2],
            borderBottomColor: colors.border.default,
          },
        ]}
      >
        <View
          style={[
            styles.searchInputBox,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderColor: isSearchFocused ? colors.brand.accentInk : colors.border.strong,
              borderRadius: radius.lg,
              paddingLeft: spacing[3],
              paddingRight: spacing[1],
              gap: spacing[2],
            },
          ]}
        >
          <SearchIcon size={18} color={colors.ink.muted} />
          <ContinuitySheetTextInput
            testID="o02-search-input"
            value={inputValue}
            onChangeText={setInputValue}
            onFocus={() => setIsSearchFocused(true)}
            onBlur={() => setIsSearchFocused(false)}
            placeholder="Nhập mã CK (DGC, FPT...) hoặc phân hệ..."
            placeholderTextColor={colors.ink.subtle}
            autoCapitalize="characters"
            autoCorrect={false}
            returnKeyType="search"
            accessibilityLabel="Tìm kiếm mã chứng khoán hoặc phân hệ"
            style={[
              styles.searchInput,
              webInputOutlineStyle,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.body.fontSize,
              },
            ]}
          />
          {inputValue.length > 0 ? (
            <Pressable
              testID="o02-clear-btn"
              onPress={() => {
                setInputValue("");
                setDebouncedQuery("");
              }}
              accessibilityRole="button"
              accessibilityLabel="Xóa từ khóa tìm kiếm"
              style={({ pressed }) => [
                styles.clearBtn,
                {
                  borderRadius: radius.md,
                  backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                },
              ]}
            >
              <CloseIcon size={16} color={colors.ink.muted} />
            </Pressable>
          ) : null}
        </View>
      </View>

      <ContinuitySheetScrollView
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={[
          styles.scrollContent,
          {
            padding: spacing[4],
            paddingBottom: spacing[4] + insets.bottom,
            gap: spacing[4],
          },
        ]}
      >
        {!normQuery && recentTickers.length > 0 ? (
          <View style={{ gap: spacing[2] }}>
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                fontWeight: "600",
              }}
            >
              Mã gần đây
            </Text>
            <View style={[styles.chipWrap, { gap: spacing[2] }]}>
              {recentTickers.map((ticker) => (
                <Pressable
                  key={ticker}
                  testID={`o02-recent-${ticker}`}
                  onPress={() => handleSelectTicker(ticker)}
                  hitSlop={{ top: 6, bottom: 6 }}
                  accessibilityRole="button"
                  accessibilityLabel={`Mở hồ sơ mã ${ticker}`}
                  style={({ pressed }) => [
                    styles.shortcutPill,
                    {
                      backgroundColor: pressed
                        ? colors.surface.surfaceHover
                        : colors.brand.accentSoft,
                      borderColor: colors.border.strong,
                      borderRadius: radius.pill,
                      paddingHorizontal: spacing[3],
                    },
                  ]}
                >
                  <Text
                    maxFontSizeMultiplier={maxScale}
                    style={[
                      TABULAR_NUMS_STYLE,
                      {
                        color: colors.brand.accentInk,
                        fontFamily: typography.fontFamily.monoPrimary,
                        fontSize: typography.scale.label.fontSize,
                        fontWeight: "700",
                      },
                    ]}
                  >
                    {ticker}
                  </Text>
                </Pressable>
              ))}
            </View>
          </View>
        ) : null}

        {matchedShortcuts.length > 0 ? (
          <View style={{ gap: spacing[2] }}>
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                fontWeight: "600",
              }}
            >
              {`Lối tắt ${availableShortcuts.length} Phân hệ FinIntel`}
            </Text>
            <View style={[styles.chipWrap, { gap: spacing[2] }]}>
              {matchedShortcuts.map((shortcut) => (
                <Pressable
                  key={shortcut.id}
                  testID={`o02-module-${shortcut.id}`}
                  onPress={() => handleSelectModule(shortcut)}
                  hitSlop={{ top: 6, bottom: 6 }}
                  accessibilityRole="button"
                  accessibilityLabel={`${shortcut.label} — ${shortcut.subtitle}`}
                  style={({ pressed }) => [
                    styles.shortcutPill,
                    {
                      backgroundColor: pressed
                        ? colors.surface.surfaceHover
                        : colors.surface.surfaceMuted,
                      borderColor: colors.border.default,
                      borderRadius: radius.pill,
                      paddingHorizontal: spacing[3],
                    },
                  ]}
                >
                  <Text
                    numberOfLines={1}
                    maxFontSizeMultiplier={maxScale}
                    style={{
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.label.fontSize,
                      fontWeight: "600",
                    }}
                  >
                    {shortcut.label}
                  </Text>
                </Pressable>
              ))}
            </View>
          </View>
        ) : null}

        <View style={{ gap: spacing[2] }}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "600",
            }}
          >
            {isSearchingIssuers
              ? "Đang tìm doanh nghiệp..."
              : normQuery
                ? `Kết quả Doanh nghiệp (${matchedIssuers.length})`
                : "Doanh nghiệp niêm yết"}
          </Text>

          {isSearchingIssuers ? (
            <View style={{ gap: spacing[2] }} testID="o02-issuers-loading">
              <SkeletonShimmer height={52} />
              <SkeletonShimmer height={52} />
              <SkeletonShimmer height={52} />
            </View>
          ) : issuersQuery.isError && !issuersQuery.data ? (
            <ErrorRetry
              testID="o02-issuers-error"
              title="Không tải được danh sách doanh nghiệp"
              message={issuersQuery.error.message}
              onRetry={() => {
                void issuersQuery.refetch();
              }}
            />
          ) : showEmptyIssuers ? (
            <EmptyState
              testID="o02-issuers-empty"
              title={
                isFinancialInstitution
                  ? `Mã ${upperQuery} thuộc nhóm Ngân hàng / Chứng khoán / Bảo hiểm`
                  : `Không tìm thấy doanh nghiệp phù hợp với “${inputValue.trim()}”`
              }
              description={
                isFinancialInstitution
                  ? "FinIntel tập trung vào doanh nghiệp phi tài chính niêm yết (HOSE, HNX, UPCOM) theo chuẩn kế toán VAS nên chưa hỗ trợ nhóm định chế tài chính."
                  : "Kiểm tra lại mã chứng khoán (VD: DGC, FPT, HPG, VNM) hoặc tên doanh nghiệp phi tài chính."
              }
              actionLabel={inputValue.length > 0 ? "Xóa từ khóa" : undefined}
              onAction={
                inputValue.length > 0
                  ? () => {
                      setInputValue("");
                      setDebouncedQuery("");
                    }
                  : undefined
              }
            />
          ) : (
            <View
              style={[
                styles.issuerListCard,
                {
                  backgroundColor: colors.surface.surface,
                  borderColor: colors.border.default,
                  borderRadius: radius.lg,
                },
              ]}
            >
              {matchedIssuers.map((item, idx) => {
                const isLast = idx === matchedIssuers.length - 1;
                const sectorLabel =
                  item.icb_name_level3 ?? item.icb_name_level2 ?? "Chưa phân ngành";
                return (
                  <Pressable
                    key={item.issuer_id || item.ticker}
                    testID={`o02-issuer-${item.ticker}`}
                    onPress={() => handleSelectTicker(item.ticker)}
                    accessibilityRole="button"
                    accessibilityLabel={`Mở hồ sơ ${item.ticker}, ${item.company_name_vn ?? ""}`}
                    style={({ pressed }) => [
                      styles.issuerRow,
                      {
                        backgroundColor: pressed
                          ? colors.surface.surfaceHover
                          : "transparent",
                        borderBottomColor: colors.border.default,
                        borderBottomWidth: isLast ? 0 : StyleSheet.hairlineWidth,
                        paddingHorizontal: spacing[3],
                        paddingVertical: spacing["2_5"],
                        gap: spacing["2_5"],
                      },
                    ]}
                  >
                    <CompanyIcon size={18} color={colors.ink.subtle} />
                    <View style={styles.issuerInfo}>
                      <View style={[styles.issuerTopLine, { gap: spacing[2] }]}>
                        <Text
                          style={[
                            TABULAR_NUMS_STYLE,
                            {
                              color: colors.brand.accentInk,
                              fontFamily: typography.fontFamily.monoPrimary,
                              fontSize: typography.scale.sectionTitle.fontSize,
                              fontWeight: "700",
                            },
                          ]}
                        >
                          {item.ticker}
                        </Text>
                        {item.exchange ? (
                          <View
                            style={[
                              styles.exchangeBadge,
                              {
                                backgroundColor: colors.surface.surfaceMuted,
                                borderRadius: radius.sm,
                                paddingHorizontal: spacing["1_5"],
                              },
                            ]}
                          >
                            <Text
                              style={[
                                TABULAR_NUMS_STYLE,
                                {
                                  color: colors.ink.muted,
                                  fontFamily: typography.fontFamily.monoPrimary,
                                  fontSize: typography.scale.caption.fontSize,
                                  fontWeight: "600",
                                },
                              ]}
                            >
                              {item.exchange}
                            </Text>
                          </View>
                        ) : null}
                        <Text
                          numberOfLines={1}
                          style={{
                            color: colors.ink.subtle,
                            fontFamily: typography.fontFamily.sansPrimary,
                            fontSize: typography.scale.caption.fontSize,
                            flexShrink: 1,
                          }}
                        >
                          {sectorLabel}
                        </Text>
                      </View>
                      <Text
                        numberOfLines={1}
                        style={{
                          color: colors.ink.primary,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.bodyCompact.fontSize,
                          lineHeight: typography.scale.bodyCompact.lineHeight,
                        }}
                      >
                        {item.company_name_vn ?? "Chưa cập nhật tên doanh nghiệp"}
                      </Text>
                    </View>
                    <ChevronRightIcon size={16} color={colors.ink.subtle} />
                  </Pressable>
                );
              })}
            </View>
          )}
        </View>
      </ContinuitySheetScrollView>
    </ContinuitySheet>
  );
}

const styles = StyleSheet.create({
  searchBarWrap: {
    borderBottomWidth: 1,
  },
  searchInputBox: {
    minHeight: 46,
    borderWidth: 1,
    borderCurve: "continuous",
    flexDirection: "row",
    alignItems: "center",
  },
  searchInput: {
    flex: 1,
    minWidth: 0,
    minHeight: 44,
    paddingVertical: 8,
  },
  clearBtn: {
    width: 44,
    height: 44,
    alignItems: "center",
    justifyContent: "center",
  },
  scrollContent: {
    flexGrow: 1,
  },
  chipWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  shortcutPill: {
    minHeight: 34,
    minWidth: 44,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  issuerListCard: {
    borderWidth: 1,
    borderCurve: "continuous",
    overflow: "hidden",
  },
  issuerRow: {
    minHeight: 52,
    flexDirection: "row",
    alignItems: "center",
  },
  issuerInfo: {
    flex: 1,
    flexShrink: 1,
    minWidth: 0,
    gap: 2,
  },
  issuerTopLine: {
    flexDirection: "row",
    alignItems: "center",
  },
  exchangeBadge: {
    paddingVertical: 1,
  },
});
