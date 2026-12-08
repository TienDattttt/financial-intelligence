import React, { useContext } from "react";
import { Text } from "react-native";
import { Tabs, useRouter, type Href } from "expo-router";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import {
  CompanyIcon,
  MoreIcon,
  OverviewIcon,
  ScreenerIcon,
  WatchlistIcon,
} from "@/components/icons";
import { useGlobalContext } from "@/context/global-context";
import { useTheme } from "@/theme/theme-context";
import { triggerTabSwitchHaptic } from "@/utils/haptics";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

export default function TabsLayout(): React.ReactElement {
  const router = useRouter();
  const { colors, platform, spacing, typography } = useTheme();
  const { lastTicker } = useGlobalContext();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const maxScale = typography.numericRules.dynamicType.chromeMaxScale;

  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        animation: "none",
        tabBarHideOnKeyboard: true,
        tabBarActiveTintColor: colors.brand.accentInk,
        tabBarInactiveTintColor: colors.ink.muted,
        tabBarIconStyle: {
          height: 22,
        },
        tabBarStyle: {
          height: Math.max(platform.chrome.tabBarHeight, 62) + insets.bottom,
          paddingBottom: insets.bottom,
          paddingTop: spacing["1_5"],
          backgroundColor: colors.surface.surface,
          borderTopColor: colors.border.default,
          borderTopWidth: 1,
        },
        tabBarLabel: ({ color, children }) => (
          <Text
            numberOfLines={1}
            maxFontSizeMultiplier={maxScale}
            style={{
              color,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.tabLabel.fontSize,
              lineHeight: typography.scale.tabLabel.lineHeight,
              fontWeight: "600",
            }}
          >
            {children}
          </Text>
        ),
      }}
    >
      <Tabs.Screen
        name="index"
        options={{
          title: "Tổng quan",
          tabBarAccessibilityLabel: "Tổng quan, thẻ 1 trên 5",
          tabBarButtonTestID: "tab-overview",
          tabBarIcon: ({ color }) => (
            <OverviewIcon size={20} color={typeof color === "string" ? color : colors.ink.muted} />
          ),
        }}
        listeners={{
          tabPress: () => {
            void triggerTabSwitchHaptic();
          },
        }}
      />

      <Tabs.Screen
        name="screener"
        options={{
          title: "Sàng lọc",
          tabBarAccessibilityLabel: "Sàng lọc, thẻ 2 trên 5",
          tabBarButtonTestID: "tab-screener",
          tabBarIcon: ({ color }) => (
            <ScreenerIcon size={20} color={typeof color === "string" ? color : colors.ink.muted} />
          ),
        }}
        listeners={{
          tabPress: () => {
            void triggerTabSwitchHaptic();
          },
        }}
      />

      <Tabs.Screen
        name="company-entry"
        options={{
          title: "Hồ sơ",
          tabBarAccessibilityLabel: "Hồ sơ doanh nghiệp, thẻ 3 trên 5",
          tabBarButtonTestID: "tab-company-entry",
          tabBarIcon: ({ color }) => (
            <CompanyIcon size={20} color={typeof color === "string" ? color : colors.ink.muted} />
          ),
        }}
        listeners={{
          tabPress: (e) => {
            e.preventDefault();
            void triggerTabSwitchHaptic();
            router.push(`/companies/${encodeURIComponent(lastTicker)}` as Href);
          },
        }}
      />

      <Tabs.Screen
        name="watchlist"
        options={{
          title: "Theo dõi",
          tabBarAccessibilityLabel: "Theo dõi, thẻ 4 trên 5",
          tabBarButtonTestID: "tab-watchlist",
          tabBarIcon: ({ color }) => (
            <WatchlistIcon size={20} color={typeof color === "string" ? color : colors.ink.muted} />
          ),
        }}
        listeners={{
          tabPress: () => {
            void triggerTabSwitchHaptic();
          },
        }}
      />

      <Tabs.Screen
        name="more"
        options={{
          title: "Thêm",
          tabBarAccessibilityLabel: "Thêm, thẻ 5 trên 5",
          tabBarButtonTestID: "tab-more",
          tabBarIcon: ({ color }) => (
            <MoreIcon size={20} color={typeof color === "string" ? color : colors.ink.muted} />
          ),
        }}
        listeners={{
          tabPress: () => {
            void triggerTabSwitchHaptic();
          },
        }}
      />
    </Tabs>
  );
}
