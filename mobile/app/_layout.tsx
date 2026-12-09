import React, { useContext, useEffect, useRef, useState } from "react";
import { BackHandler, Modal, Platform, StyleSheet, View } from "react-native";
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
import { BottomSheetModalProvider, useBottomSheetModal } from "@gorhom/bottom-sheet";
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
import { NetworkProvider, useNetworkStatus } from "@/cache/network-context";
import { PUBLIC_CACHE_MAX_AGE_MS, createPublicSqlitePersister } from "@/cache/sqlite-persister";
import { OfflineStaleBanner, ToastProvider } from "@/components";
import { GlobalContextProvider } from "@/context/global-context";
import {
  attachNotificationResponseListener,
  configureForegroundNotificationHandler,
} from "@/notifications/push-manager";
import { UnlockScreen } from "@/screens/auth/unlock-screen";
import { CommandSearchSheet } from "@/screens/overlays/command-search-sheet";
import { GlobalContextSheet } from "@/screens/overlays/global-context-sheet";
import {
  OverlayProvider,
  useOptionalOverlayActions,
} from "@/screens/overlays/overlay-provider";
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

export const unstable_settings = {
  anchor: "(tabs)",
};

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };
const DEFAULT_INITIAL_METRICS: Metrics = {
  frame: { x: 0, y: 0, width: 390, height: 844 },
  insets: ZERO_INSETS,
};

const useSafeBottomSheetModal =
  typeof useBottomSheetModal === "function"
    ? useBottomSheetModal
    : () => ({ dismiss: () => false, dismissAll: () => undefined });

function RootShell({ fontsReady }: { readonly fontsReady: boolean }): React.ReactElement {
  const router = useRouter();
  const { colors, mode, spacing, zIndex } = useTheme();
  const session = useSession();
  const network = useNetworkStatus();
  const overlayActions = useOptionalOverlayActions();
  const closeAllOverlays = overlayActions?.closeAllOverlays;
  const bottomSheetModal = useSafeBottomSheetModal();
  const dismissAllBottomSheets = bottomSheetModal?.dismissAll;
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const splashHiddenRef = useRef(false);

  useEffect(() => {
    configureForegroundNotificationHandler();
    return attachNotificationResponseListener((href) => {
      router.push(href as Href);
    });
  }, [router]);

  useEffect(() => {
    const shouldDismissTransientSheets =
      session.status === "locked" ||
      session.isPrivacyShieldVisible ||
      (session.status !== "authenticated" && session.status !== "guest");
    if (shouldDismissTransientSheets) {
      closeAllOverlays?.();
      try {
        dismissAllBottomSheets?.();
      } catch {
        // Ignore teardown errors when running inside stripped Jest mocks.
      }
    }
  }, [closeAllOverlays, dismissAllBottomSheets, session.isPrivacyShieldVisible, session.status]);

  useEffect(() => {
    if (session.status !== "locked") {
      return;
    }
    const subscription = BackHandler.addEventListener("hardwareBackPress", () => true);
    return () => subscription.remove();
  }, [session.status]);

  useEffect(() => {
    if (!splashHiddenRef.current && fontsReady && session.status !== "loading") {
      splashHiddenRef.current = true;
      void SplashScreen.hideAsync().catch(() => {
        // Ignore splash hide errors on non-native environments.
      });
    }
  }, [fontsReady, session.status]);

  const showOfflineBanner = session.status !== "locked" && !network.isOnline;

  return (
    <View style={[styles.rootFlex, { backgroundColor: colors.surface.canvas }]}>
      <StatusBar style={mode === "dark" ? "light" : "dark"} />

      {showOfflineBanner ? (
        <View
          testID="root-offline-overlay"
          style={{
            paddingTop: insets.top + spacing[1],
            paddingHorizontal: spacing[3],
            paddingBottom: spacing[1],
            backgroundColor: colors.surface.canvas,
            zIndex: zIndex.floatingCompareBar,
          }}
        >
          <OfflineStaleBanner testID="root-offline-stale-banner" />
        </View>
      ) : null}

      <View style={styles.rootFlex}>
        <Stack screenOptions={{ headerShown: false }}>
          <Stack.Screen name="+not-found" options={{ title: "Không tìm thấy trang" }} />
        </Stack>
      </View>

      {session.status !== "locked" ? (
        <>
          <GlobalContextSheet />
          <CommandSearchSheet />
        </>
      ) : null}

      {session.status === "locked" ? (
        Platform.OS === "web" ? (
          <View
            testID="root-biometric-lock-gate"
            accessibilityViewIsModal
            style={[
              StyleSheet.absoluteFill,
              {
                backgroundColor: colors.surface.canvas,
                zIndex: zIndex.modal,
              },
            ]}
          >
            <UnlockScreen />
          </View>
        ) : (
          <Modal
            visible
            transparent={false}
            statusBarTranslucent
            navigationBarTranslucent
            animationType="none"
            onRequestClose={() => {
              // Prevent Android hardware back from popping routes behind the lock gate.
            }}
          >
            <View
              testID="root-biometric-lock-gate"
              accessibilityViewIsModal
              style={[
                styles.rootFlex,
                {
                  backgroundColor: colors.surface.canvas,
                },
              ]}
            >
              <UnlockScreen />
              <AppSwitcherShield visible={session.isPrivacyShieldVisible} useModal={false} />
            </View>
          </Modal>
        )
      ) : null}

      {session.status !== "locked" || Platform.OS === "web" ? (
        <AppSwitcherShield visible={session.isPrivacyShieldVisible} />
      ) : null}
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
    const detachRollover = persister.attachSnapshotRollover(queryClient);
    return () => {
      detachRollover();
      queryClient.clear();
    };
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
});
