import React, { useContext, useEffect, useRef, useState } from "react";
import { StyleSheet, View } from "react-native";
import { Stack, useRouter, type ErrorBoundaryProps, type Href } from "expo-router";
import { useFonts } from "expo-font";
import * as SplashScreen from "expo-splash-screen";
import { StatusBar } from "expo-status-bar";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import {
  SafeAreaInsetsContext,
  SafeAreaProvider,
  initialWindowMetrics,
  type Metrics,
} from "react-native-safe-area-context";
import { QueryClient } from "@tanstack/react-query";
import { PersistQueryClientProvider } from "@tanstack/react-query-persist-client";
import { BottomSheetModalProvider } from "@gorhom/bottom-sheet";
import {
  IBMPlexSans_400Regular,
  IBMPlexSans_500Medium,
  IBMPlexSans_600SemiBold,
  IBMPlexSans_700Bold,
} from "@expo-google-fonts/ibm-plex-sans";
import {
  IBMPlexMono_400Regular,
  IBMPlexMono_500Medium,
  IBMPlexMono_600SemiBold,
  IBMPlexMono_700Bold,
} from "@expo-google-fonts/ibm-plex-mono";

import { getPinnedSnapshotId, shouldRetryQuery } from "@/api/client";
import { AppSwitcherShield } from "@/auth/app-switcher-shield";
import { SessionProvider, useSession } from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { PUBLIC_CACHE_MAX_AGE_MS, createPublicSqlitePersister } from "@/cache/sqlite-persister";
import { OfflineStaleBanner, ToastProvider } from "@/components";
import { GlobalContextProvider } from "@/context/global-context";
import { attachNotificationResponseListener } from "@/notifications/push-manager";
import { UnlockScreen } from "@/screens/auth/unlock-screen";
import { CommandSearchSheet } from "@/screens/overlays/command-search-sheet";
import { GlobalContextSheet } from "@/screens/overlays/global-context-sheet";
import { OverlayProvider, useOptionalOverlays } from "@/screens/overlays/overlay-provider";
import { RouteErrorBoundary } from "@/screens/system/route-error-boundary";
import { initSentryTelemetry } from "@/telemetry/sentry";
import { ThemeProvider, useTheme } from "@/theme/theme-context";

initSentryTelemetry();

try {
  void SplashScreen.preventAutoHideAsync().catch(() => {
    // Splash screen may already be controlled or unavailable on web/tests.
  });
} catch {
  // Ignore synchronous splash screen guards in headless test runners.
}

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };
const DEFAULT_INITIAL_METRICS: Metrics = {
  frame: { x: 0, y: 0, width: 390, height: 844 },
  insets: ZERO_INSETS,
};

function RootShell({ fontsReady }: { readonly fontsReady: boolean }): React.ReactElement {
  const router = useRouter();
  const { colors, mode, platform, spacing, zIndex } = useTheme();
  const session = useSession();
  const overlays = useOptionalOverlays();
  const closeAllOverlays = overlays?.closeAllOverlays;
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const splashHiddenRef = useRef(false);

  useEffect(() => {
    return attachNotificationResponseListener((href) => {
      router.push(href as Href);
    });
  }, [router]);

  useEffect(() => {
    if (session.status !== "authenticated" && session.status !== "guest") {
      closeAllOverlays?.();
    }
  }, [closeAllOverlays, session.status]);

  useEffect(() => {
    if (!splashHiddenRef.current && fontsReady && session.status !== "loading") {
      splashHiddenRef.current = true;
      void SplashScreen.hideAsync().catch(() => {
        // Ignore splash hide errors on non-native environments.
      });
    }
  }, [fontsReady, session.status]);

  return (
    <View style={[styles.rootFlex, { backgroundColor: colors.surface.canvas }]}>
      <StatusBar style={mode === "dark" ? "light" : "dark"} />
      <Stack screenOptions={{ headerShown: false }}>
        <Stack.Screen name="+not-found" options={{ title: "Không tìm thấy trang" }} />
      </Stack>

      {session.status !== "locked" ? (
        <>
          <View
            testID="root-offline-overlay"
            pointerEvents="box-none"
            style={[
              styles.offlineOverlay,
              {
                top: insets.top + platform.chrome.topBarHeight + spacing[1],
                paddingHorizontal: spacing[3],
                zIndex: zIndex.floatingCompareBar,
              },
            ]}
          >
            <OfflineStaleBanner testID="root-offline-stale-banner" />
          </View>
          <GlobalContextSheet />
          <CommandSearchSheet />
        </>
      ) : null}

      {session.status === "locked" ? (
        <View
          testID="root-biometric-lock-gate"
          accessibilityViewIsModal
          style={[
            StyleSheet.absoluteFillObject,
            {
              backgroundColor: colors.surface.canvas,
              zIndex: zIndex.modal,
            },
          ]}
        >
          <UnlockScreen />
        </View>
      ) : null}

      <AppSwitcherShield visible={session.isPrivacyShieldVisible} />
    </View>
  );
}

export function ErrorBoundary(props: ErrorBoundaryProps): React.ReactElement {
  return <RouteErrorBoundary {...props} />;
}

export default function RootLayout(): React.ReactElement {
  const [fontsLoaded, fontError] = useFonts({
    "IBM Plex Sans": IBMPlexSans_400Regular,
    "IBM Plex Mono": IBMPlexMono_400Regular,
    IBMPlexSans_400Regular,
    IBMPlexSans_500Medium,
    IBMPlexSans_600SemiBold,
    IBMPlexSans_700Bold,
    IBMPlexMono_400Regular,
    IBMPlexMono_500Medium,
    IBMPlexMono_600SemiBold,
    IBMPlexMono_700Bold,
  });

  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 60_000,
            gcTime: PUBLIC_CACHE_MAX_AGE_MS,
            retry: shouldRetryQuery,
          },
        },
      }),
  );

  const [persister] = useState(() =>
    createPublicSqlitePersister(() => getPinnedSnapshotId()),
  );

  useEffect(() => {
    void SplashScreen.preventAutoHideAsync().catch(() => {
      // Splash screen may already be prevented or unavailable on web/tests.
    });
  }, []);

  useEffect(() => {
    return persister.attachSnapshotRollover(queryClient);
  }, [persister, queryClient]);

  const fontsReady = fontsLoaded || Boolean(fontError);

  return (
    <GestureHandlerRootView style={styles.rootFlex}>
      <SafeAreaProvider initialMetrics={initialWindowMetrics ?? DEFAULT_INITIAL_METRICS}>
        <ThemeProvider>
          <GlobalContextProvider>
            <NetworkProvider>
              <PersistQueryClientProvider
                client={queryClient}
                persistOptions={persister.persistOptions}
              >
                <SessionProvider queryClient={queryClient} autoHideSplash={false}>
                  <ToastProvider>
                    <BottomSheetModalProvider>
                      <OverlayProvider>
                        <RootShell fontsReady={fontsReady} />
                      </OverlayProvider>
                    </BottomSheetModalProvider>
                  </ToastProvider>
                </SessionProvider>
              </PersistQueryClientProvider>
            </NetworkProvider>
          </GlobalContextProvider>
        </ThemeProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}

const styles = StyleSheet.create({
  rootFlex: {
    flex: 1,
  },
  offlineOverlay: {
    position: "absolute",
    left: 0,
    right: 0,
  },
});
