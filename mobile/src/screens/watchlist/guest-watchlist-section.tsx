import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useRouter, type Href } from "expo-router";

import { useIssuerSearchQuery } from "@/api/queries/meta-and-issuers";
import {
  type MarketChangeItem,
  useMarketChangesQuery,
} from "@/api/queries/overview";
import { normalizeWatchlistTicker } from "@/api/queries/workspace";
import { parseWatchlistImportJson } from "@/cache/guest-watchlist-core";
import {
  MAX_GUEST_WATCHLIST_ITEMS,
  addGuestWatchlistTicker,
  getGuestWatchlistTickers,
  importGuestWatchlistTickers,
  removeGuestWatchlistTicker,
} from "@/cache/guest-watchlist-store";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  Button,
  ChevronRightIcon,
  CloseIcon,
  EmptyState,
  FormField,
  RiskTierBadge,
  SkeletonShimmer,
  WatchlistIcon,
  useToast,
} from "@/components";
import {
  RiskDistributionBar,
  type RiskDistributionSegment,
} from "@/components/finance-visuals";
import { useGlobalContext } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import {
  JSON_MIME_TYPE,
  JSON_UTI,
  exportTextFile,
  pickJsonTextFile,
} from "@/utils/export-file-io";
import {
  MINUS_SIGN,
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatNumberVi,
  formatPercentVi,
} from "@/utils/format-vn";
import {
  triggerDestructiveWarningHaptic,
  triggerErrorHaptic,
  triggerPrimaryActionHaptic,
} from "@/utils/haptics";

function formatPdDeltaShortVi(decimalDelta: number | null | undefined): string | null {
  if (typeof decimalDelta !== "number" || !Number.isFinite(decimalDelta)) return null;
  const pp = decimalDelta * 100;
  if (Math.abs(pp) < 0.05) return "0,0 điểm %";
  const formatted = formatNumberVi(Math.abs(pp), 1);
  return pp > 0 ? `+${formatted} điểm %` : `${MINUS_SIGN}${formatted} điểm %`;
}

export function TickerAutocompleteChips({
  query,
  existingTickers,
  onSelect,
  testIDPrefix = "s16-suggest",
}: {
  readonly query: string;
  readonly existingTickers: readonly string[];
  readonly onSelect: (ticker: string) => void;
  readonly testIDPrefix?: string;
}): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();
  const trimmed = query.trim();
  const [debounced, setDebounced] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(trimmed), trimmed.length < 1 ? 0 : 220);
    return () => clearTimeout(timer);
  }, [trimmed]);

  const searchQuery = useIssuerSearchQuery(debounced, {
    enabled: debounced.length >= 1,
  });

  const suggestions = useMemo(() => {
    const items = searchQuery.data?.items ?? [];
    const existing = new Set(existingTickers.map((t) => t.toUpperCase()));
    return items
      .filter((it) => !existing.has(it.ticker.toUpperCase()))
      .slice(0, 6);
  }, [existingTickers, searchQuery.data?.items]);

  if (debounced.length < 1 || suggestions.length === 0) return null;

  return (
    <View testID={`${testIDPrefix}-list`} style={[styles.suggestRow, { gap: spacing["1_5"] }]}>
      {suggestions.map((issuer) => (
        <Pressable
          key={issuer.ticker}
          testID={`${testIDPrefix}-${issuer.ticker}`}
          accessibilityRole="button"
          accessibilityLabel={`Chọn nhanh mã ${issuer.ticker}`}
          onPress={() => onSelect(issuer.ticker)}
          style={({ pressed }) => [
            styles.suggestChip,
            {
              backgroundColor: pressed
                ? colors.surface.surfaceHover
                : colors.brand.accentSoft,
              borderColor: colors.brand.accentInk,
              borderRadius: radius.pill,
              paddingHorizontal: spacing["2_5"],
              paddingVertical: spacing[1],
            },
          ]}
        >
          <Text
            numberOfLines={1}
            style={{
              color: colors.brand.accentInk,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "700",
            }}
          >
            {issuer.ticker}
          </Text>
          {issuer.company_name_vn ? (
            <Text
              numberOfLines={1}
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                maxWidth: 140,
              }}
            >
              {sanitizeTextVi(issuer.company_name_vn)}
            </Text>
          ) : null}
        </Pressable>
      ))}
    </View>
  );
}

export function WatchlistPortfolioRiskStrip({
  tickers,
  changesMap,
  onCompare,
  testID = "s16-portfolio-risk-strip",
}: {
  readonly tickers: readonly string[];
  readonly changesMap: ReadonlyMap<string, MarketChangeItem>;
  readonly onCompare: () => void;
  readonly testID?: string;
}): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();

  const stats = useMemo(() => {
    const tierCounts: Record<"R1" | "R2" | "R3" | "R4" | "R5", number> = {
      R1: 0,
      R2: 0,
      R3: 0,
      R4: 0,
      R5: 0,
    };
    let deterioratedCount = 0;
    let newFlagsCount = 0;
    let matchedCount = 0;

    for (const ticker of tickers) {
      const item = changesMap.get(ticker.toUpperCase());
      if (!item) continue;
      matchedCount += 1;
      const tier = item.risk_tier_curr?.toUpperCase();
      if (tier === "R1" || tier === "R2" || tier === "R3" || tier === "R4" || tier === "R5") {
        tierCounts[tier] += 1;
      }
      if (item.deteriorated) deterioratedCount += 1;
      newFlagsCount += item.new_red_flag_codes?.length ?? 0;
    }

    const segments: RiskDistributionSegment[] = [
      { key: "R1", label: "R1", count: tierCounts.R1, tone: "low" },
      { key: "R2", label: "R2", count: tierCounts.R2, tone: "accent" },
      { key: "R3", label: "R3", count: tierCounts.R3, tone: "mid" },
      { key: "R4", label: "R4", count: tierCounts.R4, tone: "high" },
      { key: "R5", label: "R5", count: tierCounts.R5, tone: "high" },
    ];
    return { segments, deterioratedCount, newFlagsCount, matchedCount };
  }, [changesMap, tickers]);

  if (tickers.length === 0) return null;

  const canCompare = tickers.length >= 2;

  return (
    <View
      testID={testID}
      style={[
        styles.riskStripBox,
        {
          backgroundColor: colors.surface.surfaceMuted,
          borderColor: colors.border.default,
          borderRadius: radius.md,
          padding: spacing[3],
          gap: spacing[2],
        },
      ]}
    >
      <View style={styles.sectionHeaderRow}>
        <View style={styles.flexOne}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "700",
            }}
          >
            Phân bổ rủi ro danh mục (R1–R5)
          </Text>
          <Text
            testID={`${testID}-summary`}
            style={[
              TABULAR_NUMS_STYLE,
              {
                color:
                  stats.deterioratedCount > 0 || stats.newFlagsCount > 0
                    ? colors.risk.high
                    : colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
                marginTop: 2,
              },
            ]}
          >
            {`${formatIntegerVi(stats.deterioratedCount)} xấu đi · ${formatIntegerVi(stats.newFlagsCount)} cờ đỏ mới`}
          </Text>
        </View>
        {canCompare ? (
          <Button
            testID="s16-compare-watchlist-btn"
            title="So sánh (2–5 mã)"
            variant="secondary"
            size="sm"
            onPress={onCompare}
          />
        ) : null}
      </View>

      {stats.matchedCount > 0 ? (
        <RiskDistributionBar
          testID="s16-portfolio-risk-bar"
          segments={stats.segments}
          total={stats.matchedCount}
        />
      ) : null}
    </View>
  );
}

export function EnrichedWatchlistTickerRow({
  ticker,
  change,
  isLast,
  isNoteTarget = false,
  tickerTestID,
  removeTestID,
  noteTestID,
  removeAccessibilityLabel,
  onOpenCompany,
  onSelectNote,
  onRemove,
}: {
  readonly ticker: string;
  readonly change?: MarketChangeItem;
  readonly isLast: boolean;
  readonly isNoteTarget?: boolean;
  readonly tickerTestID: string;
  readonly removeTestID: string;
  readonly noteTestID?: string;
  readonly removeAccessibilityLabel: string;
  readonly onOpenCompany: () => void;
  readonly onSelectNote?: () => void;
  readonly onRemove: () => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const deltaText = formatPdDeltaShortVi(change?.distress_prob_delta);
  const deltaPositive = (change?.distress_prob_delta ?? 0) > 0.0005;
  const deltaNegative = (change?.distress_prob_delta ?? 0) < -0.0005;
  const hasTierTransition =
    Boolean(change?.risk_tier_prev) &&
    Boolean(change?.risk_tier_curr) &&
    change?.risk_tier_prev !== change?.risk_tier_curr;

  return (
    <View
      style={[
        styles.groupedRow,
        {
          borderBottomWidth: isLast ? 0 : StyleSheet.hairlineWidth,
          borderBottomColor: colors.border.default,
          backgroundColor: isNoteTarget ? colors.brand.accentSoft : colors.surface.surface,
        },
      ]}
    >
      <Pressable
        testID={tickerTestID}
        onPress={onOpenCompany}
        accessibilityRole="button"
        accessibilityLabel={`Mở hồ sơ doanh nghiệp ${ticker}`}
        style={({ pressed }) => [
          styles.tickerMainBtn,
          {
            paddingHorizontal: spacing[3],
            paddingVertical: spacing["2_5"],
            backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
          },
        ]}
      >
        <View style={[styles.flexOne, { gap: 3 }]}>
          <View style={[styles.tickerTopLine, { gap: spacing["1_5"] }]}>
            <Text
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.sectionTitle.fontSize,
                  fontWeight: "700",
                },
              ]}
            >
              {ticker}
            </Text>
            {change?.risk_tier_curr ? (
              <RiskTierBadge tier={change.risk_tier_curr} compact />
            ) : null}
            {hasTierTransition ? (
              <Text
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: change?.deteriorated ? colors.risk.high : colors.risk.low,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "700",
                  },
                ]}
              >
                {`${change?.risk_tier_prev} → ${change?.risk_tier_curr}`}
              </Text>
            ) : null}
          </View>

          <Text
            numberOfLines={1}
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
            }}
          >
            {change?.company_name_vn
              ? `${sanitizeTextVi(change.company_name_vn)}${change.icb_name_level2 ? ` · ${sanitizeTextVi(change.icb_name_level2)}` : ""}`
              : "Xem hồ sơ phân tích"}
          </Text>

          {change ? (
            <View style={[styles.metricsLine, { gap: spacing[2] }]}>
              <Text
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: "600",
                  },
                ]}
              >
                {`PD 1N: ${formatPercentVi(change.distress_prob_curr, { decimals: 1 })}`}
              </Text>
              {deltaText ? (
                <Text
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: deltaPositive
                        ? colors.risk.high
                        : deltaNegative
                          ? colors.risk.low
                          : colors.ink.subtle,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "700",
                    },
                  ]}
                >
                  {deltaText}
                </Text>
              ) : null}
              <View
                style={[
                  styles.flagPill,
                  {
                    backgroundColor:
                      change.red_flag_count_curr > 0
                        ? colors.risk.highSoft
                        : colors.surface.surfaceMuted,
                    borderRadius: radius.sm,
                    paddingHorizontal: spacing["1_5"],
                    paddingVertical: 1,
                  },
                ]}
              >
                <Text
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color:
                        change.red_flag_count_curr > 0
                          ? colors.risk.high
                          : colors.ink.subtle,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "700",
                    },
                  ]}
                >
                  {`${formatIntegerVi(change.red_flag_count_curr)} cờ đỏ`}
                </Text>
              </View>
            </View>
          ) : null}
        </View>
        <ChevronRightIcon size={16} color={colors.ink.subtle} />
      </Pressable>

      {onSelectNote && noteTestID ? (
        <Pressable
          testID={noteTestID}
          onPress={onSelectNote}
          accessibilityRole="button"
          accessibilityLabel={`Xem ghi chú của ${ticker}`}
          style={({ pressed }) => [
            styles.noteTargetBtn,
            {
              borderLeftColor: colors.border.default,
              backgroundColor: isNoteTarget
                ? colors.brand.accentSoft
                : pressed
                  ? colors.surface.surfaceHover
                  : "transparent",
              paddingHorizontal: spacing["2_5"],
            },
          ]}
        >
          <Text
            style={{
              color: isNoteTarget ? colors.brand.accentInk : colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "600",
            }}
          >
            Ghi chú
          </Text>
        </Pressable>
      ) : null}

      <Pressable
        testID={removeTestID}
        onPress={onRemove}
        accessibilityRole="button"
        accessibilityLabel={removeAccessibilityLabel}
        style={({ pressed }) => [
          styles.removeIconBtn,
          {
            borderLeftColor: colors.border.default,
            backgroundColor: pressed ? colors.risk.highSoft : "transparent",
          },
        ]}
      >
        <CloseIcon size={18} color={colors.risk.high} />
      </Pressable>
    </View>
  );
}

export function GuestWatchlistSection(): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const { scope, periodType, setLastTicker } = useGlobalContext();

  const [tickers, setTickers] = useState<string[]>([]);
  const [hydrated, setHydrated] = useState(false);
  const [draftTicker, setDraftTicker] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);
  const [mutating, setMutating] = useState(false);

  const marketChangesQuery = useMarketChangesQuery({
    scope,
    periodType,
    limit: 50,
    tickers,
    enabled: hydrated && tickers.length > 0,
  });

  const changesMap = useMemo(() => {
    const map = new Map<string, MarketChangeItem>();
    for (const item of marketChangesQuery.data?.items ?? []) {
      map.set(item.ticker.toUpperCase(), item);
    }
    return map;
  }, [marketChangesQuery.data?.items]);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const stored = await getGuestWatchlistTickers();
        if (active) setTickers(stored);
      } finally {
        if (active) setHydrated(true);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const addNormalizedTicker = useCallback(
    async (rawSymbol: string) => {
      if (mutating) return;
      const normalized = normalizeWatchlistTicker(rawSymbol);
      if (!normalized) {
        void triggerErrorHaptic();
        setInputError("Mã chứng khoán chỉ gồm 1–10 ký tự chữ hoặc số (VD: VNM, FPT).");
        return;
      }
      if (tickers.includes(normalized)) {
        void triggerErrorHaptic();
        setInputError(`Mã ${normalized} đã có trong danh sách cục bộ.`);
        return;
      }
      if (tickers.length >= MAX_GUEST_WATCHLIST_ITEMS) {
        void triggerErrorHaptic();
        setInputError(`Đã đạt giới hạn tối đa ${MAX_GUEST_WATCHLIST_ITEMS} mã ở chế độ Khách.`);
        return;
      }

      setMutating(true);
      setInputError(null);
      try {
        const updated = await addGuestWatchlistTicker(normalized);
        setTickers(updated);
        setDraftTicker("");
        void triggerPrimaryActionHaptic();
        showToast(`Đã thêm ${normalized} vào danh sách theo dõi cục bộ.`, "success");
      } catch {
        void triggerErrorHaptic();
        setInputError("Không thể lưu mã vào bộ nhớ thiết bị.");
      } finally {
        setMutating(false);
      }
    },
    [mutating, showToast, tickers],
  );

  const handleRemoveTicker = useCallback(
    async (ticker: string) => {
      if (mutating) return;
      setMutating(true);
      try {
        const updated = await removeGuestWatchlistTicker(ticker);
        setTickers(updated);
        void triggerDestructiveWarningHaptic();
      } catch {
        void triggerErrorHaptic();
        showToast("Không thể xóa mã khỏi bộ nhớ thiết bị.", "error");
      } finally {
        setMutating(false);
      }
    },
    [mutating, showToast],
  );

  const handleOpenCompany = useCallback(
    (ticker: string) => {
      setLastTicker(ticker);
      router.push(`/companies/${encodeURIComponent(ticker)}` as Href);
    },
    [router, setLastTicker],
  );

  const handleCompare = useCallback(() => {
    const subset = tickers.slice(0, 5).map(encodeURIComponent).join(",");
    router.push(`/compare?tickers=${subset}` as Href);
  }, [router, tickers]);

  const handleExportGuestJson = useCallback(async () => {
    if (mutating) return;
    setMutating(true);
    try {
      await exportTextFile({
        content: JSON.stringify(tickers, null, 2),
        filename: "finintel-watchlist.json",
        mimeType: JSON_MIME_TYPE,
        uti: JSON_UTI,
        dialogTitle: "Xuất danh sách theo dõi (JSON)",
      });
      void triggerPrimaryActionHaptic();
      showToast("Đã xuất tệp finintel-watchlist.json.", "success");
    } catch {
      void triggerErrorHaptic();
      showToast("Không thể xuất tệp JSON danh sách theo dõi.", "error");
    } finally {
      setMutating(false);
    }
  }, [mutating, showToast, tickers]);

  const handleImportGuestJson = useCallback(async () => {
    if (mutating) return;
    setMutating(true);
    try {
      const picked = await pickJsonTextFile();
      if (picked.status === "canceled") {
        return;
      }
      if (picked.status === "error") {
        void triggerErrorHaptic();
        setInputError(picked.errorVi);
        showToast(picked.errorVi, "error");
        return;
      }
      const parsed = parseWatchlistImportJson(picked.text);
      if (!parsed.ok) {
        void triggerErrorHaptic();
        setInputError(parsed.errorVi);
        showToast(parsed.errorVi, "error");
        return;
      }
      const outcome = await importGuestWatchlistTickers(parsed.tickers);
      setTickers(outcome.tickers);
      setInputError(null);
      void triggerPrimaryActionHaptic();
      showToast(`Đã nhập ${outcome.addedCount} mã vào danh sách theo dõi cục bộ.`, "success");
    } catch {
      void triggerErrorHaptic();
      const errMsg = "Không thể nhập tệp JSON danh sách theo dõi.";
      setInputError(errMsg);
      showToast(errMsg, "error");
    } finally {
      setMutating(false);
    }
  }, [mutating, showToast]);

  return (
    <View testID="s16-guest-watchlist-panel" style={{ gap: spacing[3] }}>
      <View
        testID="s16-guest-sync-cta"
        style={[
          styles.card,
          {
            backgroundColor: colors.brand.accentSoft,
            borderColor: colors.brand.accentInk,
            borderRadius: radius.lg,
            padding: spacing[4],
            gap: spacing[2],
          },
        ]}
      >
        <Text
          style={{
            color: colors.brand.accentInk,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            lineHeight: typography.scale.sectionTitle.lineHeight,
            fontWeight: "700",
          }}
        >
          Đăng nhập để đồng bộ Watchlist lên Cloud
        </Text>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.bodyCompact.fontSize,
            lineHeight: typography.scale.bodyCompact.lineHeight,
          }}
        >
          Danh sách hiện lưu trực tiếp trên thiết bị và sẽ tự động chuyển lên tài khoản Cloud ngay khi bạn đăng nhập.
        </Text>
        <View style={styles.ctaRow}>
          <Button
            testID="s16-guest-login-btn"
            title="Đăng nhập ngay"
            variant="primary"
            size="sm"
            onPress={() => router.push("/(auth)/login" as Href)}
          />
        </View>
      </View>

      <View
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing[4],
            gap: spacing[3],
          },
        ]}
      >
        <View style={styles.sectionHeaderRow}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              lineHeight: typography.scale.sectionTitle.lineHeight,
              fontWeight: "700",
            }}
          >
            Danh sách theo dõi cục bộ
          </Text>
          <Text
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.label.fontSize,
                fontWeight: "600",
              },
            ]}
          >
            {`${tickers.length}/${MAX_GUEST_WATCHLIST_ITEMS}`}
          </Text>
        </View>

        <View style={[styles.suggestRow, { gap: spacing[2] }]}>
          <Button
            testID="s16-export-json-btn"
            title="Xuất JSON"
            variant="secondary"
            size="sm"
            disabled={mutating}
            onPress={() => {
              void handleExportGuestJson();
            }}
          />
          <Button
            testID="s16-import-json-btn"
            title="Nhập JSON"
            variant="secondary"
            size="sm"
            disabled={mutating}
            onPress={() => {
              void handleImportGuestJson();
            }}
          />
        </View>

        <View style={[styles.addRow, { gap: spacing[2] }]}>
          <View style={styles.flexOne}>
            <FormField
              testID="s16-guest-ticker-input"
              label="Thêm mã chứng khoán"
              value={draftTicker}
              onChangeText={(next) => {
                setDraftTicker(next);
                if (inputError) setInputError(null);
              }}
              placeholder="VD: VNM, FPT, DGC"
              monospace
              autoCapitalize="characters"
              autoCorrect={false}
              maxLength={10}
              returnKeyType="done"
              onSubmitEditing={() => {
                void addNormalizedTicker(draftTicker);
              }}
            />
          </View>
          <View style={styles.addBtnWrap}>
            <Button
              testID="s16-guest-add-btn"
              title="Thêm"
              variant="secondary"
              size="md"
              loading={mutating}
              onPress={() => {
                void addNormalizedTicker(draftTicker);
              }}
            />
          </View>
        </View>

        <TickerAutocompleteChips
          query={draftTicker}
          existingTickers={tickers}
          testIDPrefix="s16-guest-suggest"
          onSelect={(symbol) => {
            void addNormalizedTicker(symbol);
          }}
        />

        {inputError ? (
          <Text
            testID="s16-guest-error"
            accessibilityLiveRegion="polite"
            style={{
              color: colors.risk.high,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              lineHeight: typography.scale.caption.lineHeight,
            }}
          >
            {inputError}
          </Text>
        ) : null}

        {hydrated && tickers.length > 0 ? (
          <WatchlistPortfolioRiskStrip
            tickers={tickers}
            changesMap={changesMap}
            onCompare={handleCompare}
          />
        ) : null}

        {!hydrated ? (
          <View style={{ gap: spacing[2] }}>
            <SkeletonShimmer height={56} />
            <SkeletonShimmer height={56} />
          </View>
        ) : tickers.length === 0 ? (
          <EmptyState
            testID="s16-guest-empty"
            icon={<WatchlistIcon size={22} color={colors.ink.muted} />}
            title="Chưa có mã theo dõi"
            description="Thêm mã cổ phiếu Việt Nam để mở nhanh hồ sơ doanh nghiệp và đồng bộ lên Cloud khi đăng nhập."
          />
        ) : (
          <View
            style={[
              styles.insetGroup,
              {
                borderColor: colors.border.default,
                borderRadius: radius.md,
              },
            ]}
          >
            {tickers.map((ticker, idx) => (
              <EnrichedWatchlistTickerRow
                key={ticker}
                ticker={ticker}
                change={changesMap.get(ticker.toUpperCase())}
                isLast={idx === tickers.length - 1}
                tickerTestID={`s16-guest-ticker-${ticker}`}
                removeTestID={`s16-guest-remove-${ticker}`}
                removeAccessibilityLabel={`Xóa ${ticker} khỏi danh sách`}
                onOpenCompany={() => handleOpenCompany(ticker)}
                onRemove={() => {
                  void handleRemoveTicker(ticker);
                }}
              />
            ))}
          </View>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  riskStripBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  ctaRow: {
    flexDirection: "row",
    alignItems: "center",
    marginTop: 4,
  },
  sectionHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  addRow: {
    flexDirection: "row",
    alignItems: "flex-end",
  },
  flexOne: {
    flex: 1,
    minWidth: 0,
  },
  addBtnWrap: {
    paddingBottom: 1,
  },
  suggestRow: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  suggestChip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  insetGroup: {
    borderWidth: 1,
    borderCurve: "continuous",
    overflow: "hidden",
  },
  groupedRow: {
    flexDirection: "row",
    alignItems: "stretch",
    minHeight: 62,
  },
  tickerMainBtn: {
    flex: 1,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  tickerTopLine: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
  },
  metricsLine: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
    marginTop: 2,
  },
  flagPill: {
    borderCurve: "continuous",
  },
  noteTargetBtn: {
    minHeight: 52,
    minWidth: 64,
    borderLeftWidth: StyleSheet.hairlineWidth,
    alignItems: "center",
    justifyContent: "center",
  },
  removeIconBtn: {
    width: 48,
    minHeight: 52,
    borderLeftWidth: StyleSheet.hairlineWidth,
    alignItems: "center",
    justifyContent: "center",
  },
});
