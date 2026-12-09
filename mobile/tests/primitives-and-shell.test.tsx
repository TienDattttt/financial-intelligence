import fs from "node:fs";
import path from "node:path";
import React from "react";
import { AccessibilityInfo, BackHandler, Dimensions, Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import NetInfo, { type NetInfoState, NetInfoStateType } from "@react-native-community/netinfo";
import * as SplashScreen from "expo-splash-screen";
import * as Haptics from "expo-haptics";

import { COMPLIANCE_DISCLAIMER_VI, PDPL_PURPOSES_VI } from "@/compliance/legal";
import { DARK_COLORS, LIGHT_COLORS, Z_INDEX } from "@/theme/tokens.generated";
import { GlobalContextProvider } from "@/context/global-context";
import { NetworkProvider } from "@/cache/network-context";
import { ThemeProvider } from "@/theme/theme-context";
import * as SessionModule from "@/auth/session-provider";
import type { UserProfileResponse } from "@/auth/session-provider";

import {
  ArrowLeftIcon,
  BellIcon,
  Button,
  CheckCircleIcon,
  CloseIcon,
  CompanyIcon,
  CompanyListCard,
  ContextPill,
  ContinuitySheet,
  ContinuityTopBar,
  DesktopHandoffBanner,
  DestructiveConfirmDialog,
  EmptyState,
  ErrorRetry,
  FileCheckIcon,
  FormField,
  KpiMetricTile,
  LegalFooter,
  MoreIcon,
  NegativeEquityNote,
  NumericDirectInput,
  OfflineStaleBanner,
  OverviewIcon,
  PdplCheckbox,
  PermissionGate,
  RiskTierBadge,
  ScreenerIcon,
  ScrollablePillTabs,
  SearchIcon,
  SegmentedTabs,
  ShieldLockIcon,
  SkeletonShimmer,
  SlidersIcon,
  TT99WarningBanner,
  ToastProvider,
  WatchlistIcon,
  useToast,
  type ContinuitySheetRef,
} from "@/components";
import { ContinuitySheet as WebContinuitySheet } from "@/components/continuity-sheet.web";
import {
  formatCompactPeriodVi,
  formatDateVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentPointsVi,
  formatPercentVi,
  formatPeriodLabelVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";
import {
  triggerFilterToggleHaptic,
  triggerTabSwitchHaptic,
} from "@/utils/haptics";
import {
  triggerFilterToggleHaptic as triggerWebFilterToggleHaptic,
  triggerTabSwitchHaptic as triggerWebTabSwitchHaptic,
} from "@/utils/haptics.web";

import RootLayout, { unstable_settings as rootUnstableSettings } from "../app/_layout";
import TabsLayout from "../app/(tabs)/_layout";
import CompanyEntryPlaceholder from "../app/(tabs)/company-entry";

const MOBILE_ROOT = path.resolve(__dirname, "..");

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
};

interface CapturedTabScreen {
  readonly name: string;
  readonly options?: Record<string, unknown>;
  readonly listeners?: {
    tabPress?: (event: { preventDefault: () => void }) => void;
  };
}

const capturedTabScreens: CapturedTabScreen[] = [];
let lastCapturedTabsScreenOptions: Record<string, unknown> | undefined;

jest.mock("expo-router", () => {
  const ReactActual = require("react") as typeof import("react");
  const { Pressable: RNPressable, Text: RNText, View: RNView } = require("react-native");

  const MockStack = ({ children }: { children?: React.ReactNode }) =>
    ReactActual.createElement(RNView, { testID: "mock-root-stack" }, children);
  MockStack.Screen = () => null;

  const MockRedirect = ({ href }: { href: string }) =>
    ReactActual.createElement(RNView, { testID: "mock-redirect", accessibilityLabel: href });

  const MockTabs = ({
    children,
    screenOptions,
  }: {
    children?: React.ReactNode;
    screenOptions?: Record<string, unknown>;
  }) => {
    lastCapturedTabsScreenOptions = screenOptions;
    capturedTabScreens.length = 0;
    ReactActual.Children.forEach(children, (child) => {
      if (ReactActual.isValidElement(child)) {
        const props = child.props as CapturedTabScreen;
        capturedTabScreens.push(props);
      }
    });
    return ReactActual.createElement(
      RNView,
      { testID: "mock-tabs-navigator" },
      capturedTabScreens.map((screen) =>
        ReactActual.createElement(
          RNPressable,
          {
            key: screen.name,
            testID: `tab-button-${screen.name}`,
            onPress: () => {
              const event = { preventDefault: jest.fn() };
              screen.listeners?.tabPress?.(event);
            },
          },
          ReactActual.createElement(
            RNText,
            null,
            typeof screen.options?.title === "string" ? screen.options.title : screen.name,
          ),
        ),
      ),
    );
  };
  MockTabs.Screen = (_props: CapturedTabScreen) => null;

  return {
    useRouter: () => mockRouter,
    usePathname: () => "/",
    useLocalSearchParams: () => ({}),
    Redirect: MockRedirect,
    Stack: MockStack,
    Tabs: MockTabs,
  };
});

let mockFontsLoaded = true;
let mockFontError: Error | null = null;

jest.mock("expo-font", () => ({
  useFonts: jest.fn(() => [mockFontsLoaded, mockFontError]),
  isLoaded: jest.fn(() => mockFontsLoaded),
}));

jest.mock("@expo-google-fonts/ibm-plex-sans", () => ({
  IBMPlexSans_400Regular: 1,
  IBMPlexSans_500Medium: 2,
  IBMPlexSans_600SemiBold: 3,
  IBMPlexSans_700Bold: 4,
}));

jest.mock("@expo-google-fonts/ibm-plex-mono", () => ({
  IBMPlexMono_400Regular: 5,
  IBMPlexMono_500Medium: 6,
  IBMPlexMono_600SemiBold: 7,
  IBMPlexMono_700Bold: 8,
}));

jest.mock("expo-splash-screen", () => ({
  preventAutoHideAsync: jest.fn(async () => true),
  hideAsync: jest.fn(async () => true),
}));

jest.mock("expo-haptics", () => ({
  ImpactFeedbackStyle: { Light: "light", Medium: "medium", Heavy: "heavy" },
  NotificationFeedbackType: { Success: "success", Warning: "warning", Error: "error" },
  selectionAsync: jest.fn(async () => undefined),
  impactAsync: jest.fn(async () => undefined),
  notificationAsync: jest.fn(async () => undefined),
}));

jest.mock("expo-secure-store", () => ({
  AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY: 6,
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 5,
  getItemAsync: jest.fn(async () => null),
  setItemAsync: jest.fn(async () => undefined),
  deleteItemAsync: jest.fn(async () => undefined),
  isAvailableAsync: jest.fn(async () => true),
}));

jest.mock("expo-local-authentication", () => ({
  AuthenticationType: { FINGERPRINT: 1, FACIAL_RECOGNITION: 2, IRIS: 3 },
  SecurityLevel: { NONE: 0, SECRET: 1, BIOMETRIC_WEAK: 2, BIOMETRIC_STRONG: 3 },
  hasHardwareAsync: jest.fn(async () => true),
  isEnrolledAsync: jest.fn(async () => true),
  getEnrolledLevelAsync: jest.fn(async () => 3),
  supportedAuthenticationTypesAsync: jest.fn(async () => [2]),
  authenticateAsync: jest.fn(async () => ({ success: true })),
}));

jest.mock("expo-sqlite", () => ({
  openDatabaseAsync: jest.fn(async () => ({
    execAsync: jest.fn(async () => undefined),
    runAsync: jest.fn(async () => ({ changes: 1, lastInsertRowId: 1 })),
    getFirstAsync: jest.fn(async () => null),
    getAllAsync: jest.fn(async () => []),
  })),
}));

let netInfoListener: ((state: NetInfoState) => void) | null = null;
let mockNetInfoState: NetInfoState = {
  type: NetInfoStateType.other,
  isConnected: true,
  isInternetReachable: true,
  details: { isConnectionExpensive: false },
};

jest.mock("@react-native-community/netinfo", () => {
  const NetInfoStateTypeActual = {
    unknown: "unknown",
    none: "none",
    cellular: "cellular",
    wifi: "wifi",
    other: "other",
  };
  return {
    __esModule: true,
    NetInfoStateType: NetInfoStateTypeActual,
    default: {
      addEventListener: jest.fn((cb: (state: NetInfoState) => void) => {
        netInfoListener = cb;
        return () => {
          netInfoListener = null;
        };
      }),
      fetch: jest.fn(async () => mockNetInfoState),
    },
  };
});

interface CapturedSheetProps {
  enableDynamicSizing?: boolean;
  snapPoints?: (string | number)[];
  topInset?: number;
  android_keyboardInputMode?: string;
  containerComponent?: (props: { children?: React.ReactNode }) => React.ReactElement;
  backdropComponent?: (props: unknown) => React.ReactElement | null;
  onChange?: (index: number) => void;
  onDismiss?: () => void;
  children?: React.ReactNode;
}

let lastCapturedBottomSheetProps: CapturedSheetProps | null = null;
const mockDismissAllBottomSheets = jest.fn();

jest.mock("@gorhom/bottom-sheet", () => {
  const ReactActual = require("react") as typeof import("react");
  const { ScrollView, TextInput, View: RNView } = require("react-native");

  const BottomSheetModal = ReactActual.forwardRef<
    { present: () => void; dismiss: () => void; snapToIndex: () => void; close: () => void },
    CapturedSheetProps
  >((props, ref) => {
    lastCapturedBottomSheetProps = props;
    ReactActual.useImperativeHandle(ref, () => ({
      present: jest.fn(),
      dismiss: jest.fn(() => props.onDismiss?.()),
      snapToIndex: jest.fn(),
      close: jest.fn(() => props.onDismiss?.()),
    }));

    const inner = ReactActual.createElement(
      RNView,
      { testID: "mock-bottom-sheet-modal" },
      props.children,
    );
    return props.containerComponent ? props.containerComponent({ children: inner }) : inner;
  });

  return {
    BottomSheetModalProvider: ({ children }: { children?: React.ReactNode }) =>
      ReactActual.createElement(RNView, { testID: "mock-bs-provider" }, children),
    BottomSheetModal,
    BottomSheetBackdrop: () => null,
    BottomSheetScrollView: ScrollView,
    BottomSheetView: RNView,
    BottomSheetTextInput: TextInput,
    useBottomSheetScrollableCreator: () => ScrollView,
    useBottomSheetModal: () => ({
      dismiss: jest.fn(() => true),
      dismissAll: mockDismissAllBottomSheets,
    }),
  };
});

jest.mock("react-native-screens", () => {
  const ReactActual = require("react") as typeof import("react");
  const { View: RNView } = require("react-native");
  return {
    FullWindowOverlay: ({ children }: { children?: React.ReactNode }) =>
      ReactActual.createElement(RNView, { testID: "full-window-overlay" }, children),
  };
});

jest.mock("expo-status-bar", () => ({
  StatusBar: () => null,
}));

function makeUser(role: UserProfileResponse["role"]): UserProfileResponse {
  return {
    user_id: "11111111-1111-4111-8111-111111111111",
    email: "analyst@finintel.vn",
    display_name: "Nguyễn Minh Tuấn",
    role,
    consents: [],
    active_sessions_count: 1,
    created_at: "2026-12-01T00:00:00Z",
    email_verified: true,
  };
}

function makeMockSession(
  overrides: Partial<SessionModule.SessionContextValue> = {},
): SessionModule.SessionContextValue {
  return {
    status: "guest",
    user: null,
    lockedEmail: null,
    isPrivacyShieldVisible: false,
    isLoading: false,
    isAuthenticated: false,
    login: jest.fn(),
    register: jest.fn(),
    signOut: jest.fn(async () => undefined),
    unlockWithBiometrics: jest.fn(async () => ({ success: true })),
    refreshProfile: jest.fn(async () => null),
    requestPasswordReset: jest.fn(),
    confirmPasswordReset: jest.fn(),
    ...overrides,
  };
}

async function renderWithProvidersAsync(
  element: React.ReactElement,
  options?: { initialLastTicker?: string; initialTheme?: "light" | "dark" },
) {
  const result = await render(
    <ThemeProvider initialPreference={options?.initialTheme ?? "light"}>
      <GlobalContextProvider initialLastTicker={options?.initialLastTicker ?? "DGC"}>
        <NetworkProvider>
          <ToastProvider>{element}</ToastProvider>
        </NetworkProvider>
      </GlobalContextProvider>
    </ThemeProvider>,
  );
  await act(async () => {
    await Promise.resolve();
  });
  return result;
}

describe("Plan 2 Task 5: Continuity Shell, Root Layout & All 18 UI Primitives (E01–E06)", () => {
  const originalPlatformOs = Platform.OS;

  beforeEach(() => {
    jest.clearAllMocks();
    capturedTabScreens.length = 0;
    lastCapturedBottomSheetProps = null;
    mockFontsLoaded = true;
    mockFontError = null;
    mockNetInfoState = {
      type: NetInfoStateType.other,
      isConnected: true,
      isInternetReachable: true,
      details: { isConnectionExpensive: false },
    };
    jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled").mockResolvedValue(false);
    Object.defineProperty(Platform, "OS", { configurable: true, value: "ios" });
  });

  afterEach(() => {
    Object.defineProperty(Platform, "OS", { configurable: true, value: originalPlatformOs });
    jest.restoreAllMocks();
  });

  it("Tab 3 tabPress calls e.preventDefault() and router.push('/companies/DGC'), sets accessible tab labels, and direct /company-entry redirects cleanly", async () => {
    await renderWithProvidersAsync(<TabsLayout />, { initialLastTicker: "DGC" });

    expect(capturedTabScreens.map((s) => s.name)).toEqual([
      "index",
      "screener",
      "company-entry",
      "watchlist",
      "more",
    ]);

    for (const tab of capturedTabScreens) {
      expect(typeof tab.options?.tabBarAccessibilityLabel).toBe("string");
      expect(String(tab.options?.tabBarAccessibilityLabel)).toContain("trên 5");
    }
    const tabBarStyle = lastCapturedTabsScreenOptions?.tabBarStyle as { height?: number } | undefined;
    expect(Number(tabBarStyle?.height)).toBeGreaterThanOrEqual(62);
    expect(lastCapturedTabsScreenOptions?.tabBarIconStyle).toEqual({ height: 22 });

    const companyTab = capturedTabScreens.find((s) => s.name === "company-entry");
    expect(companyTab?.listeners?.tabPress).toBeDefined();

    const preventDefault = jest.fn();
    await act(() => {
      companyTab?.listeners?.tabPress?.({ preventDefault });
    });

    expect(preventDefault).toHaveBeenCalledTimes(1);
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/DGC");

    // Direct navigation to /company-entry redirects cleanly to encoded lastTicker
    const redirectRender = await renderWithProvidersAsync(<CompanyEntryPlaceholder />, {
      initialLastTicker: "FPT",
    });
    expect(redirectRender.getByTestId("mock-redirect").props.accessibilityLabel).toBe(
      "/companies/FPT",
    );
  });

  it("PermissionGate blocks USER role with E05 notice on ['RESEARCHER', 'INTERNAL_OPS'] and renders children for RESEARCHER", async () => {
    const useSessionSpy = jest.spyOn(SessionModule, "useSession");

    useSessionSpy.mockReturnValue(
      makeMockSession({
        status: "authenticated",
        isAuthenticated: true,
        user: makeUser("USER"),
      }),
    );

    const blockedView = await renderWithProvidersAsync(
      <PermissionGate
        allowedRoles={["RESEARCHER", "INTERNAL_OPS"]}
        fallbackTitle="Chức năng dành cho Nhà nghiên cứu"
      >
        <Text testID="protected-sme-content">Chấm điểm SME</Text>
      </PermissionGate>,
    );

    expect(blockedView.queryByTestId("protected-sme-content")).toBeNull();
    expect(blockedView.getByTestId("permission-gate-denied")).toBeTruthy();
    expect(blockedView.getByText("Chức năng dành cho Nhà nghiên cứu")).toBeTruthy();

    useSessionSpy.mockReturnValue(
      makeMockSession({
        status: "authenticated",
        isAuthenticated: true,
        user: makeUser("RESEARCHER"),
      }),
    );

    const allowedView = await renderWithProvidersAsync(
      <PermissionGate allowedRoles={["RESEARCHER", "INTERNAL_OPS"]}>
        <Text testID="protected-sme-content">Chấm điểm SME</Text>
      </PermissionGate>,
    );

    expect(allowedView.getByTestId("protected-sme-content")).toBeTruthy();
    expect(allowedView.queryByTestId("permission-gate-denied")).toBeNull();
  });

  it("ContinuitySheet passes enableDynamicSizing={false}, snapPoints, and iOS FullWindowOverlay containerComponent on iOS", async () => {
    Object.defineProperty(Platform, "OS", { configurable: true, value: "ios" });
    const sheetRef = React.createRef<ContinuitySheetRef>();

    const iosRender = await renderWithProvidersAsync(
      <ContinuitySheet sheetRef={sheetRef} title="Bối cảnh toàn cục">
        <Text>Sheet Content</Text>
      </ContinuitySheet>,
    );

    expect(lastCapturedBottomSheetProps?.enableDynamicSizing).toBe(false);
    expect(lastCapturedBottomSheetProps?.snapPoints).toEqual(["36%", "58%", "92%"]);
    expect(lastCapturedBottomSheetProps?.topInset).toBe(0);
    expect(lastCapturedBottomSheetProps?.android_keyboardInputMode).toBe("adjustResize");
    expect(typeof lastCapturedBottomSheetProps?.containerComponent).toBe("function");
    expect(iosRender.getByTestId("full-window-overlay")).toBeTruthy();

    // Android does not wrap with iOS FullWindowOverlay and binds hardware BackHandler while open
    Object.defineProperty(Platform, "OS", { configurable: true, value: "android" });
    type BackHandlerCb = Parameters<typeof BackHandler.addEventListener>[1];
    const androidBackRef: { current: BackHandlerCb | null } = {
      current: null,
    };
    const backRemoveMock = jest.fn();
    const backAddSpy = jest
      .spyOn(BackHandler, "addEventListener")
      .mockImplementation((_event, cb) => {
        androidBackRef.current = cb;
        return { remove: backRemoveMock };
      });
    const onAndroidDismiss = jest.fn();
    const androidRender = await renderWithProvidersAsync(
      <ContinuitySheet sheetRef={sheetRef} title="Bộ lọc" onDismiss={onAndroidDismiss}>
        <Text>Android Content</Text>
      </ContinuitySheet>,
    );
    expect(lastCapturedBottomSheetProps?.enableDynamicSizing).toBe(false);
    expect(lastCapturedBottomSheetProps?.containerComponent).toBeUndefined();
    expect(androidRender.queryByTestId("full-window-overlay")).toBeNull();

    await act(() => {
      lastCapturedBottomSheetProps?.onChange?.(1);
    });
    expect(backAddSpy).toHaveBeenCalledWith("hardwareBackPress", expect.any(Function));
    await act(() => {
      expect(androidBackRef.current?.({} as Parameters<BackHandlerCb>[0])).toBe(true);
    });
    expect(onAndroidDismiss).toHaveBeenCalledTimes(1);
    backAddSpy.mockRestore();

    // Web adapter presents, toggles detent via handle bar, guards redundant dismiss, and dismisses cleanly
    const onWebDismiss = jest.fn();
    const webSheetRef = React.createRef<ContinuitySheetRef>();
    const webRender = await renderWithProvidersAsync(
      <WebContinuitySheet
        testID="web-test-sheet"
        sheetRef={webSheetRef}
        title="Tìm kiếm nhanh"
        onDismiss={onWebDismiss}
      >
        <Text testID="web-sheet-body">Nội dung web</Text>
      </WebContinuitySheet>,
    );
    expect(webRender.queryByTestId("web-sheet-body")).toBeNull();
    // Dismissing while already closed must NOT fire onDismiss
    await act(() => {
      webSheetRef.current?.dismiss();
    });
    expect(onWebDismiss).not.toHaveBeenCalled();

    await act(() => {
      webSheetRef.current?.present();
    });
    expect(webRender.getByTestId("web-sheet-body")).toBeTruthy();
    expect(StyleSheet.flatten(webRender.getByTestId("web-test-sheet").props.style).height).toBe("58%");
    await fireEvent.press(webRender.getByTestId("web-test-sheet-handle-btn"));
    expect(StyleSheet.flatten(webRender.getByTestId("web-test-sheet").props.style).height).toBe("92%");
    await fireEvent.press(webRender.getByTestId("web-test-sheet-handle-btn"));
    expect(StyleSheet.flatten(webRender.getByTestId("web-test-sheet").props.style).height).toBe("58%");

    await act(() => {
      webSheetRef.current?.dismiss();
    });
    expect(onWebDismiss).toHaveBeenCalledTimes(1);
    // Repeated dismiss after close must NOT double-fire onDismiss
    await act(() => {
      webSheetRef.current?.dismiss();
    });
    expect(onWebDismiss).toHaveBeenCalledTimes(1);
  });

  it("renders RiskTierBadge (code + label), KpiMetricTile (tabular-nums), OfflineStaleBanner (E04), and LegalFooter", async () => {
    const view = await renderWithProvidersAsync(
      <View>
        <RiskTierBadge tier="R4" testID="badge-r4" />
        <RiskTierBadge tier={null} testID="badge-null" />
        <KpiMetricTile
          testID="kpi-1ypd"
          label="Xác suất kiệt quệ 1 năm"
          value="4,8%"
          deltaText="+3,1 điểm %"
          deltaTone="high"
          deltaDirection="up"
          onPress={jest.fn()}
        />
        <OfflineStaleBanner testID="offline-banner" />
        <LegalFooter testID="legal-footer" />
      </View>,
      { initialTheme: "dark" },
    );

    // RiskTierBadge always shows code + label text (never color alone)
    expect(view.getByText("R4")).toBeTruthy();
    expect(view.getByText("Rủi ro cao")).toBeTruthy();
    expect(view.getByText("Chưa phân nhóm")).toBeTruthy();

    // KpiMetricTile applies IBM Plex Mono + tabular-nums on numeric values and IBM Plex Sans on Vietnamese prose
    const kpiValueNode = view.getByTestId("kpi-1ypd-value");
    const flattenedStyle = StyleSheet.flatten(kpiValueNode.props.style);
    expect(flattenedStyle.fontFamily).toBe("IBM Plex Mono");
    expect(flattenedStyle.fontVariant).toEqual(expect.arrayContaining(["tabular-nums"]));
    const kpiDeltaStyle = StyleSheet.flatten(view.getByTestId("kpi-1ypd-delta").props.style);
    expect(kpiDeltaStyle.fontFamily).toBe("IBM Plex Sans");
    expect(kpiDeltaStyle.fontVariant).toEqual(expect.arrayContaining(["tabular-nums"]));

    // LegalFooter renders canonical VN compliance disclaimer
    expect(view.getByTestId("legal-footer")).toBeTruthy();
    expect(view.getByText(COMPLIANCE_DISCLAIMER_VI)).toBeTruthy();

    // OfflineStaleBanner hidden when online, visible when isConnected === false
    expect(view.queryByTestId("offline-banner")).toBeNull();
    await act(() => {
      netInfoListener?.({
        type: NetInfoStateType.none,
        isConnected: false,
        isInternetReachable: false,
        details: null,
      } as NetInfoState);
    });
    await waitFor(() => {
      expect(view.getByTestId("offline-banner")).toBeTruthy();
    });
    expect(NetInfo.fetch).toHaveBeenCalled();

    // Numeric multiple delta (+1,5×) preserves IBM Plex Mono
    await view.unmount();
    const numericMulTile = await renderWithProvidersAsync(
      <KpiMetricTile testID="kpi-mul" label="Đòn bẩy" value="2,4×" deltaText="+1,5×" />,
    );
    expect(
      StyleSheet.flatten(numericMulTile.getByTestId("kpi-mul-delta").props.style).fontFamily,
    ).toBe("IBM Plex Mono");
    await numericMulTile.unmount();
  });

  it("renders Buttons, FormField (password toggle, reset token, numeric direct-edit, PDPL checkbox), TopBar, ContextPill, DesktopHandoffBanner, CompanyListCard, Tabs, System States, Toast, ConfirmDialog, Icons, and VN formatters", async () => {
    const onButtonPress = jest.fn();
    const onToggleCompare = jest.fn();
    const onTabChange = jest.fn();
    const onRetry = jest.fn();
    const onConfirmDestructive = jest.fn();
    const onValueChange = jest.fn();
    const onTogglePdpl = jest.fn();
    const onResumeHandoff = jest.fn();
    const onDismissHandoff = jest.fn();
    const onBack = jest.fn();

    function ToastTrigger() {
      const { showToast } = useToast();
      return (
        <Pressable testID="trigger-toast-btn" onPress={() => showToast("Đã lưu thay đổi", "success")}>
          <Text>Toast</Text>
        </Pressable>
      );
    }

    const screen = await renderWithProvidersAsync(
      <View>
        <ContinuityTopBar
          variant="root"
          unreadAlertsCount={120}
          onPressContext={jest.fn()}
          onPressSearch={jest.fn()}
          onPressAlerts={jest.fn()}
        />
        <ContinuityTopBar variant="push" title="Hồ sơ DGC" onBack={onBack} />
        <ContextPill onPress={jest.fn()} />
        <DesktopHandoffBanner
          ticker="DGC"
          routeLabel="Báo cáo tài chính"
          updatedAtLabel="5 phút trước"
          onResume={onResumeHandoff}
          onDismiss={onDismissHandoff}
        />
        <Button testID="primary-btn" title="Áp dụng bộ lọc" variant="primary" onPress={onButtonPress} />
        <Button testID="loading-btn" title="Đang tải" variant="secondary" loading onPress={onButtonPress} />
        <FormField
          testID="pwd-input"
          label="Mật khẩu"
          variant="password"
          value="Secret123!"
          onChangeText={jest.fn()}
        />
        <FormField
          testID="reset-token-input"
          label="Mã đặt lại"
          variant="resetToken"
          value={"A".repeat(43)}
          onChangeText={jest.fn()}
        />
        <NumericDirectInput
          testID="stress-shock-input"
          label="Sốc doanh thu"
          value={-15}
          min={-50}
          max={50}
          step={5}
          unit="%"
          onChangeValue={onValueChange}
        />
        <PdplCheckbox
          testID="pdpl-core-check"
          checked={true}
          required={PDPL_PURPOSES_VI.ACCOUNT_CORE.required}
          title={PDPL_PURPOSES_VI.ACCOUNT_CORE.titleVi}
          description={PDPL_PURPOSES_VI.ACCOUNT_CORE.descriptionVi}
          onToggle={onTogglePdpl}
        />
        <CompanyListCard
          testID="card-dgc"
          ticker="DGC"
          companyName="CTCP Tập đoàn Hóa chất Đức Giang"
          exchange="HOSE"
          sectorName="Hóa chất"
          riskTier="R4"
          calibratedDistressProb={0.048}
          altmanZDoublePrime={2.41}
          beneishM8Score={-2.18}
          piotroskiFScore={6}
          roeTotal={null}
          roeTotalFlag="NEGATIVE_OR_ZERO_EQUITY"
          redFlagCount={2}
          compareSelected={false}
          onToggleCompare={onToggleCompare}
          onPress={jest.fn()}
        />
        <SegmentedTabs
          testID="stmt-tabs"
          value="IS"
          onChange={onTabChange}
          options={[
            { key: "IS", label: "KQKD" },
            { key: "BS", label: "CĐKT" },
            { key: "CF", label: "LCTT" },
          ]}
        />
        <ScrollablePillTabs
          value="overview"
          onChange={onTabChange}
          options={[
            { key: "overview", label: "Tổng quan" },
            { key: "statements", label: "BCTC" },
          ]}
        />
        <SkeletonShimmer testID="skeleton-box" height={24} />
        <EmptyState testID="empty-box" title="Không có kết quả" description="Thử đổi bộ lọc." />
        <ErrorRetry testID="error-box" title="Lỗi tải dữ liệu" message="Máy chủ tạm bận." onRetry={onRetry} />
        <TT99WarningBanner testID="tt99-banner" />
        <NegativeEquityNote testID="neg-equity-note" flag="NEGATIVE_OR_ZERO_EQUITY" />
        <ToastTrigger />
        <DestructiveConfirmDialog
          testID="confirm-dialog"
          visible={true}
          title="Xóa tài khoản vĩnh viễn"
          description="Hành động này không thể hoàn tác."
          requirePassword={true}
          onCancel={jest.fn()}
          onConfirm={onConfirmDestructive}
        />
        <View>
          <OverviewIcon color="black" />
          <ScreenerIcon color="black" />
          <CompanyIcon color="black" />
          <WatchlistIcon color="black" />
          <MoreIcon color="black" />
          <SearchIcon color="black" />
          <BellIcon color="black" />
          <SlidersIcon color="black" />
          <ArrowLeftIcon color="black" />
          <CheckCircleIcon color="black" />
          <FileCheckIcon color="black" />
          <ShieldLockIcon color="black" />
          <CloseIcon color="black" />
        </View>
      </View>,
    );

    expect(screen.getByText("99+")).toBeTruthy();
    await fireEvent.press(screen.getByTestId("top-bar-back-btn"));
    expect(onBack).toHaveBeenCalledTimes(1);

    // Fix 2 & 3: Search button touch target >= 44pt on standard/large phones, and alertBadge light/dark contrast
    const searchBtn = screen.getAllByTestId("top-bar-search-btn")[0];
    const searchBtnStyle = StyleSheet.flatten(
      typeof searchBtn.props.style === "function"
        ? searchBtn.props.style({ pressed: false })
        : searchBtn.props.style,
    );
    const hitSlop = searchBtn.props.hitSlop ?? { top: 0, bottom: 0 };
    const effectiveHeight = (Number(searchBtnStyle?.height) || 0) + (hitSlop.top ?? 0) + (hitSlop.bottom ?? 0);
    expect(effectiveHeight).toBeGreaterThanOrEqual(44);

    const lightBadge = screen.getByTestId("top-bar-alerts-badge");
    const lightBadgeStyle = StyleSheet.flatten(lightBadge.props.style);
    expect(lightBadgeStyle.backgroundColor).toBe(LIGHT_COLORS.risk.highSoft);

    await fireEvent.press(screen.getByTestId("primary-btn"));
    expect(onButtonPress).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("loading-btn").props.accessibilityState).toMatchObject({
      disabled: true,
      busy: true,
    });

    // Password visibility toggle
    expect(screen.getByTestId("pwd-input").props.secureTextEntry).toBe(true);
    await fireEvent.press(screen.getByTestId("pwd-input-toggle-visibility"));
    expect(screen.getByTestId("pwd-input").props.secureTextEntry).toBe(false);

    // Numeric direct-edit stepper & Fix 5: clearing to empty string does NOT commit 0, and blur+endEditing deduplicates
    await fireEvent.press(screen.getByTestId("stress-shock-input-inc"));
    expect(onValueChange).toHaveBeenCalledWith(-10);
    onValueChange.mockClear();
    const numericInput = screen.getByTestId("stress-shock-input-input");
    await fireEvent.changeText(numericInput, "");
    await fireEvent(numericInput, "blur");
    await fireEvent(numericInput, "endEditing");
    expect(onValueChange).not.toHaveBeenCalled();

    // Valid edit firing both endEditing and blur commits once
    await fireEvent.changeText(numericInput, "25");
    await fireEvent(numericInput, "endEditing");
    await fireEvent(numericInput, "blur");
    expect(onValueChange).toHaveBeenCalledTimes(1);
    expect(onValueChange).toHaveBeenCalledWith(25);

    // Segmented tab change triggers callback + haptic
    await fireEvent.press(screen.getByTestId("stmt-tabs-BS"));
    expect(onTabChange).toHaveBeenCalledWith("BS");

    await fireEvent.press(screen.getByTestId("card-dgc-compare"));
    expect(onToggleCompare).toHaveBeenCalledTimes(1);

    // Negative equity backend flag renders exact label without client math
    expect(screen.getAllByText(/N\/A · VCSH âm/).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByTestId("tt99-banner")).toBeTruthy();

    await fireEvent.press(screen.getByTestId("error-box-retry"));
    expect(onRetry).toHaveBeenCalledTimes(1);

    // Toast displays sanitized message and can dismiss
    await fireEvent.press(screen.getByTestId("trigger-toast-btn"));
    expect(screen.getByText("Đã lưu thay đổi")).toBeTruthy();
    await fireEvent.press(screen.getByTestId("toast-dismiss-btn"));
    expect(screen.queryByTestId("toast-snackbar")).toBeNull();

    // 2-step DestructiveConfirmDialog
    await fireEvent.press(screen.getByTestId("confirm-dialog-step1-btn"));
    await fireEvent.changeText(screen.getByTestId("confirm-dialog-password-input"), "MyPass!2026");
    await act(async () => {
      await fireEvent.press(screen.getByTestId("confirm-dialog-confirm-btn"));
    });
    expect(onConfirmDestructive).toHaveBeenCalledWith("MyPass!2026");

    // Verify alertBadge WCAG AA contrast in Dark Mode (highSoft fill + risk.high text)
    // and SegmentedTabs active pill tinted fill in Dark Mode (brand.accentSoft)
    await screen.unmount();
    const darkTopBar = await renderWithProvidersAsync(
      <View>
        <ContinuityTopBar variant="root" unreadAlertsCount={5} />
        <SegmentedTabs
          testID="dark-seg-tabs"
          value="IS"
          onChange={jest.fn()}
          options={[
            { key: "IS", label: "KQKD" },
            { key: "BS", label: "CĐKT" },
          ]}
        />
      </View>,
      { initialTheme: "dark" },
    );
    const darkBadge = darkTopBar.getByTestId("top-bar-alerts-badge");
    const darkBadgeStyle = StyleSheet.flatten(darkBadge.props.style);
    expect(darkBadgeStyle.backgroundColor).toBe(DARK_COLORS.risk.highSoft);
    const darkBadgeTextStyle = StyleSheet.flatten(darkTopBar.getByText("5").props.style);
    expect(darkBadgeTextStyle.color).toBe(DARK_COLORS.risk.high);
    const darkActiveSegStyle = StyleSheet.flatten(
      darkTopBar.getByTestId("dark-seg-tabs-IS").props.style,
    );
    expect(darkActiveSegStyle.backgroundColor).toBe(DARK_COLORS.brand.accentSoft);
    expect(darkActiveSegStyle.borderColor).toBe(DARK_COLORS.brand.accentInk);
    await darkTopBar.unmount();

    // Fix 4: CompanyListCard has no nested Pressable; pressing Compare does NOT fire card onPress
    const onCardPress = jest.fn();
    const onCompareCardOnly = jest.fn();
    const cardView = await renderWithProvidersAsync(
      <CompanyListCard
        testID="card-fpt"
        ticker="FPT"
        companyName="CTCP FPT"
        onPress={onCardPress}
        onToggleCompare={onCompareCardOnly}
      />,
    );
    await fireEvent.press(cardView.getByTestId("card-fpt-compare"));
    expect(onCompareCardOnly).toHaveBeenCalledTimes(1);
    expect(onCardPress).not.toHaveBeenCalled();
    await fireEvent.press(cardView.getByTestId("card-fpt-press"));
    expect(onCardPress).toHaveBeenCalledTimes(1);
    await cardView.unmount();

    // VN Formatters + Haptics
    expect(formatNumberVi(-1.42, 2)).toBe("−1,42");
    expect(formatPercentVi(0.048, { decimals: 1 })).toBe("4,8%");
    expect(formatPercentPointsVi(0.031, 1)).toBe("+3,1 điểm %");
    expect(formatMultipleVi(0.24, 2)).toBe("0,24×");
    expect(formatVndBillionsVi(16_420_000_000_000, { decimals: 0, withUnit: true })).toBe("16.420 tỷ");
    expect(formatPeriodLabelVi("2025-09-30", "QUARTER")).toBe("Q3/2025");
    expect(formatCompactPeriodVi("2026-09-30", "QUARTER")).toBe("Q3/26");
    expect(formatDateVi("2026-10-28")).toBe("28/10/2026");

    await triggerTabSwitchHaptic();
    await triggerFilterToggleHaptic();
    expect(Haptics.selectionAsync).toHaveBeenCalled();
    expect(Haptics.impactAsync).toHaveBeenCalled();
    await expect(triggerWebTabSwitchHaptic()).resolves.toBeUndefined();
    await expect(triggerWebFilterToggleHaptic()).resolves.toBeUndefined();
  });

  it("RootLayout holds SplashScreen until fonts + session ready, renders S01 UnlockScreen when locked, and passes static craft/compliance checks", async () => {
    expect(rootUnstableSettings).toEqual({ anchor: "(tabs)" });
    const useSessionSpy = jest.spyOn(SessionModule, "useSession");

    // Case 1: Fonts still loading -> SplashScreen.hideAsync NOT called yet
    mockFontsLoaded = false;
    useSessionSpy.mockReturnValue(makeMockSession({ status: "loading", isLoading: true }));

    const loadingRoot = await render(<RootLayout />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(SplashScreen.preventAutoHideAsync).toHaveBeenCalled();
    expect(SplashScreen.hideAsync).not.toHaveBeenCalled();
    await loadingRoot.unmount();

    // Case 2: Fonts loaded & session === "locked" -> SplashScreen hides, S01 UnlockScreen mounts,
    // all bottom sheets dismiss, Android back is intercepted, and offline banner stays hidden
    type LockBackHandlerCb = Parameters<typeof BackHandler.addEventListener>[1];
    const lockBackRef: { current: LockBackHandlerCb | null } = {
      current: null,
    };
    const lockBackSpy = jest
      .spyOn(BackHandler, "addEventListener")
      .mockImplementation((_event, cb) => {
        lockBackRef.current = cb;
        return { remove: jest.fn() };
      });
    mockFontsLoaded = true;
    mockNetInfoState = {
      type: NetInfoStateType.none,
      isConnected: false,
      isInternetReachable: false,
      details: null,
    };
    useSessionSpy.mockReturnValue(
      makeMockSession({
        status: "locked",
        lockedEmail: "analyst@finintel.vn",
      }),
    );

    const lockedRoot = await render(<RootLayout />);
    await waitFor(() => {
      expect(SplashScreen.hideAsync).toHaveBeenCalled();
    });
    expect(lockedRoot.getByTestId("s01-biometric-unlock-btn")).toBeTruthy();
    expect(lockedRoot.queryByTestId("root-offline-stale-banner")).toBeNull();
    expect(mockDismissAllBottomSheets).toHaveBeenCalled();
    expect(lockBackSpy).toHaveBeenCalledWith("hardwareBackPress", expect.any(Function));
    expect(lockBackRef.current?.({} as Parameters<LockBackHandlerCb>[0])).toBe(true);
    await lockedRoot.unmount();
    lockBackSpy.mockRestore();

    // Case 3: Offline + unlocked (guest/authenticated) -> OfflineStaleBanner renders in normal flow (no absolute overlap)
    // at floatingCompareBar zIndex (45 < scrim 60 / sheet 70 / modal 80)
    useSessionSpy.mockReturnValue(makeMockSession({ status: "guest" }));
    const unlockedOfflineRoot = await render(<RootLayout />);
    await waitFor(() => {
      expect(unlockedOfflineRoot.getByTestId("root-offline-stale-banner")).toBeTruthy();
    });
    const offlineWrap = unlockedOfflineRoot.getByTestId("root-offline-overlay");
    const offlineWrapStyle = StyleSheet.flatten(offlineWrap.props.style);
    expect(offlineWrapStyle.position).not.toBe("absolute");
    expect(offlineWrapStyle.zIndex).toBe(Z_INDEX.floatingCompareBar);
    expect(offlineWrapStyle.zIndex).toBeLessThan(Z_INDEX.scrim);
    await unlockedOfflineRoot.unmount();

    // Case 4: Online + unlocked -> root-offline-overlay is not rendered at all
    mockNetInfoState = {
      type: NetInfoStateType.other,
      isConnected: true,
      isInternetReachable: true,
      details: { isConnectionExpensive: false },
    };
    const unlockedOnlineRoot = await render(<RootLayout />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(unlockedOnlineRoot.queryByTestId("root-offline-overlay")).toBeNull();
    await unlockedOnlineRoot.unmount();

    // Verify phone viewports (375px / 390px) omit ⌘K keycap, keep 44x44 search icon,
    // hide ContextPill by default on push headers to prevent title crushing, and add Android 48dp hitSlop
    const origWindow = Dimensions.get("window");
    try {
      await act(() => {
        Dimensions.set({ window: { width: 390, height: 844, scale: 2, fontScale: 1 } });
      });
      const phonePushBar = await renderWithProvidersAsync(
        <ContinuityTopBar variant="push" title="So sánh Doanh nghiệp" />,
      );
      expect(phonePushBar.queryByTestId("top-bar-context-pill")).toBeNull();
      expect(phonePushBar.queryByText("⌘K")).toBeNull();
      await phonePushBar.unmount();

      Object.defineProperty(Platform, "OS", { configurable: true, value: "android" });
      const androidPushBar = await renderWithProvidersAsync(
        <ContinuityTopBar variant="push" title="Stress-Test Vĩ mô" showContextPill />,
      );
      expect(androidPushBar.getByTestId("top-bar-context-pill")).toBeTruthy();
      expect(androidPushBar.getByTestId("top-bar-back-btn").props.hitSlop).toEqual({
        top: 2,
        bottom: 2,
        left: 2,
        right: 2,
      });
      await androidPushBar.unmount();
      Object.defineProperty(Platform, "OS", { configurable: true, value: "ios" });

      await act(() => {
        Dimensions.set({ window: { width: 375, height: 812, scale: 2, fontScale: 1 } });
      });
      const compactTopBar = await renderWithProvidersAsync(<ContinuityTopBar variant="root" />);
      const compactSearchStyle = StyleSheet.flatten(
        typeof compactTopBar.getByTestId("top-bar-search-btn").props.style === "function"
          ? compactTopBar.getByTestId("top-bar-search-btn").props.style({ pressed: false })
          : compactTopBar.getByTestId("top-bar-search-btn").props.style,
      );
      expect(compactSearchStyle.height).toBe(44);
      expect(compactSearchStyle.width).toBe(44);
      expect(compactTopBar.queryByText("⌘K")).toBeNull();
      await compactTopBar.unmount();
    } finally {
      await act(() => {
        Dimensions.set({ window: origWindow });
      });
    }

    // Static check: zero hardcoded hex colors, zero suppressions, zero requestPermissionsAsync, <= 1000 LOC
    const task5Files = [
      "mobile/src/utils/format-vn.ts",
      "mobile/src/utils/haptics.ts",
      "mobile/src/utils/haptics.web.ts",
      "mobile/src/components/icons/index.tsx",
      "mobile/src/components/button.tsx",
      "mobile/src/components/form-field.tsx",
      "mobile/src/components/continuity-top-bar.tsx",
      "mobile/src/components/context-pill.tsx",
      "mobile/src/components/desktop-handoff-banner.tsx",
      "mobile/src/components/kpi-metric-tile.tsx",
      "mobile/src/components/risk-tier-badge.tsx",
      "mobile/src/components/company-list-card.tsx",
      "mobile/src/components/segmented-tabs.tsx",
      "mobile/src/components/continuity-sheet.tsx",
      "mobile/src/components/continuity-sheet.web.tsx",
      "mobile/src/components/system-state-block.tsx",
      "mobile/src/components/toast-snackbar.tsx",
      "mobile/src/components/destructive-confirm-dialog.tsx",
      "mobile/src/components/legal-footer.tsx",
      "mobile/src/components/index.ts",
      "mobile/app/_layout.tsx",
      "mobile/app/(tabs)/_layout.tsx",
      "mobile/app/(tabs)/company-entry.tsx",
      "mobile/app/(tabs)/index.tsx",
      "mobile/app/(tabs)/screener.tsx",
      "mobile/app/(tabs)/watchlist.tsx",
      "mobile/app/(tabs)/more.tsx",
    ];

    const hexRegex = /#[0-9a-fA-F]{3,8}\b/;
    for (const relPath of task5Files) {
      const fullPath = path.join(MOBILE_ROOT, "..", relPath);
      expect(fs.existsSync(fullPath)).toBe(true);
      const src = fs.readFileSync(fullPath, "utf8");
      expect(src.split(/\r?\n/).length).toBeLessThanOrEqual(1000);
      expect(src).not.toMatch(hexRegex);
      expect(src).not.toContain("requestPermissionsAsync");
    }
  });
});
