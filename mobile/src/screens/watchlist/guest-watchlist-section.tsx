import React, { useCallback, useEffect, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useRouter, type Href } from "expo-router";

import { normalizeWatchlistTicker } from "@/api/queries/workspace";
import {
  MAX_GUEST_WATCHLIST_ITEMS,
  addGuestWatchlistTicker,
  getGuestWatchlistTickers,
  removeGuestWatchlistTicker,
} from "@/cache/guest-watchlist-store";
import {
  Button,
  ChevronRightIcon,
  CloseIcon,
  EmptyState,
  FormField,
  SkeletonShimmer,
  WatchlistIcon,
  useToast,
} from "@/components";
import { useGlobalContext } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";
import {
  triggerDestructiveWarningHaptic,
  triggerErrorHaptic,
  triggerPrimaryActionHaptic,
} from "@/utils/haptics";

export function GuestWatchlistSection(): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const { setLastTicker } = useGlobalContext();

  const [tickers, setTickers] = useState<string[]>([]);
  const [hydrated, setHydrated] = useState(false);
  const [draftTicker, setDraftTicker] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);
  const [mutating, setMutating] = useState(false);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const stored = await getGuestWatchlistTickers();
        if (active) {
          setTickers(stored);
        }
      } finally {
        if (active) {
          setHydrated(true);
        }
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const handleAddTicker = useCallback(async () => {
    if (mutating) return;
    const normalized = normalizeWatchlistTicker(draftTicker);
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
  }, [draftTicker, mutating, showToast, tickers]);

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
                void handleAddTicker();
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
                void handleAddTicker();
              }}
            />
          </View>
        </View>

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
          <View style={{ gap: spacing[2] }}>
            {tickers.map((ticker) => (
              <View
                key={ticker}
                style={[
                  styles.tickerRow,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.md,
                  },
                ]}
              >
                <Pressable
                  testID={`s16-guest-ticker-${ticker}`}
                  onPress={() => handleOpenCompany(ticker)}
                  accessibilityRole="button"
                  accessibilityLabel={`Mở hồ sơ doanh nghiệp ${ticker}`}
                  style={({ pressed }) => [
                    styles.tickerMainBtn,
                    {
                      paddingHorizontal: spacing[3],
                      backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                    },
                  ]}
                >
                  <View style={[styles.tickerLabelRow, { gap: spacing[2] }]}>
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
                    <Text
                      numberOfLines={1}
                      style={{
                        color: colors.ink.muted,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.bodyCompact.fontSize,
                      }}
                    >
                      Xem hồ sơ phân tích
                    </Text>
                  </View>
                  <ChevronRightIcon size={18} color={colors.ink.subtle} />
                </Pressable>

                <Pressable
                  testID={`s16-guest-remove-${ticker}`}
                  onPress={() => {
                    void handleRemoveTicker(ticker);
                  }}
                  accessibilityRole="button"
                  accessibilityLabel={`Xóa ${ticker} khỏi danh sách`}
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
  ctaRow: {
    flexDirection: "row",
    alignItems: "center",
    marginTop: 4,
  },
  sectionHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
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
  tickerRow: {
    flexDirection: "row",
    alignItems: "center",
    borderWidth: 1,
    borderCurve: "continuous",
    overflow: "hidden",
    minHeight: 52,
  },
  tickerMainBtn: {
    flex: 1,
    minHeight: 52,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  tickerLabelRow: {
    flexDirection: "row",
    alignItems: "center",
    flex: 1,
    minWidth: 0,
  },
  removeIconBtn: {
    width: 48,
    minHeight: 52,
    borderLeftWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
});
