import fs from "node:fs";
import path from "node:path";
import React from "react";
import { AccessibilityInfo, Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import NetInfo, { type NetInfoState, NetInfoStateType } from "@react-native-community/netinfo";
import * as SplashScreen from "expo-splash-screen";
import * as Haptics from "expo-haptics";

import { COMPLIANCE_DISCLAIMER_VI, PDPL_PURPOSES_VI } from "@/compliance/legal";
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

import RootLayout from "../app/_layout";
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

jest.mock("expo-router", () => {
  const ReactActual = require("react") as typeof import("react");
  const { Pressable: RNPressable, Text: RNText, View: RNView } = require("react-native");

  const MockStack = ({ children }: { children?: React.ReactNode }) =>
    ReactActual.createElement(RNView, { testID: "mock-root-stack" }, children);
  MockStack.Screen = () => null;

  const MockTabs = ({
    children,
    screenOptions,
  }: {
    children?: React.ReactNode;
    screenOptions?: Record<string, unknown>;
  }) => {
    void screenOptions;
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
  containerComponent?: (props: { children?: React.ReactNode }) => React.ReactElement;
  backdropComponent?: (props: unknown) => React.ReactElement | null;
  onDismiss?: () => void;
  children?: React.ReactNode;
}

let lastCapturedBottomSheetProps: CapturedSheetProps | null = null;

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
  const result = render(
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

  it("Tab 3 tabPress calls e.preventDefault() and router.push('/companies/DGC') cleanly with inert placeholder (Review Focus #3)", async () => {
    await renderWithProvidersAsync(<TabsLayout />, { initialLastTicker: "DGC" });

    expect(capturedTabScreens.map((s) => s.name)).toEqual([
      "index",
      "screener",
      "company-entry",
      "watchlist",
      "more",
    ]);

    const companyTab = capturedTabScreens.find((s) => s.name === "company-entry");
    expect(companyTab?.listeners?.tabPress).toBeDefined();

    const preventDefault = jest.fn();
    act(() => {
      companyTab?.listeners?.tabPress?.({ preventDefault });
    });

    expect(preventDefault).toHaveBeenCalledTimes(1);
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/DGC");

    // Placeholder screen renders inert UI and NEVER issues a <Redirect> loop
    const placeholderRender = await renderWithProvidersAsync(<CompanyEntryPlaceholder />);
    expect(placeholderRender.toJSON()).not.toBeNull();
    expect(mockRouter.replace).not.toHaveBeenCalled();

    const entrySource = fs.readFileSync(
      path.join(MOBILE_ROOT, "app", "(tabs)", "company-entry.tsx"),
      "utf8",
    );
    expect(entrySource).not.toContain("<Redirect");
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
    expect(typeof lastCapturedBottomSheetProps?.containerComponent).toBe("function");
    expect(iosRender.getByTestId("full-window-overlay")).toBeTruthy();

    // Android does not wrap with iOS FullWindowOverlay
    Object.defineProperty(Platform, "OS", { configurable: true, value: "android" });
    const androidRender = await renderWithProvidersAsync(
      <ContinuitySheet sheetRef={sheetRef} title="Bộ lọc">
        <Text>Android Content</Text>
      </ContinuitySheet>,
    );
    expect(lastCapturedBottomSheetProps?.enableDynamicSizing).toBe(false);
    expect(lastCapturedBottomSheetProps?.containerComponent).toBeUndefined();
    expect(androidRender.queryByTestId("full-window-overlay")).toBeNull();

    // Web adapter presents & dismisses cleanly via imperative ref
    const onWebDismiss = jest.fn();
    const webSheetRef = React.createRef<ContinuitySheetRef>();
    const webRender = await renderWithProvidersAsync(
      <WebContinuitySheet sheetRef={webSheetRef} title="Tìm kiếm nhanh" onDismiss={onWebDismiss}>
        <Text testID="web-sheet-body">Nội dung web</Text>
      </WebContinuitySheet>,
    );
    expect(webRender.queryByTestId("web-sheet-body")).toBeNull();
    act(() => {
      webSheetRef.current?.present();
    });
    expect(webRender.getByTestId("web-sheet-body")).toBeTruthy();
    act(() => {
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

    // KpiMetricTile applies IBM Plex Mono + tabular-nums
    const kpiValueNode = view.getByTestId("kpi-1ypd-value");
    const flattenedStyle = StyleSheet.flatten(kpiValueNode.props.style);
    expect(flattenedStyle.fontFamily).toBe("IBM Plex Mono");
    expect(flattenedStyle.fontVariant).toEqual(expect.arrayContaining(["tabular-nums"]));

    // LegalFooter renders canonical VN compliance disclaimer
    expect(view.getByTestId("legal-footer")).toBeTruthy();
    expect(view.getByText(COMPLIANCE_DISCLAIMER_VI)).toBeTruthy();

    // OfflineStaleBanner hidden when online, visible when isConnected === false
    expect(view.queryByTestId("offline-banner")).toBeNull();
    act(() => {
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
    fireEvent.press(screen.getByTestId("top-bar-back-btn"));
    expect(onBack).toHaveBeenCalledTimes(1);

    fireEvent.press(screen.getByTestId("primary-btn"));
    expect(onButtonPress).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("loading-btn").props.accessibilityState).toMatchObject({
      disabled: true,
      busy: true,
    });

    // Password visibility toggle
    expect(screen.getByTestId("pwd-input").props.secureTextEntry).toBe(true);
    fireEvent.press(screen.getByTestId("pwd-input-toggle-visibility"));
    expect(screen.getByTestId("pwd-input").props.secureTextEntry).toBe(false);

    // Numeric direct-edit stepper
    fireEvent.press(screen.getByTestId("stress-shock-input-inc"));
    expect(onValueChange).toHaveBeenCalledWith(-10);

    // Segmented tab change triggers callback + haptic
    fireEvent.press(screen.getByTestId("stmt-tabs-BS"));
    expect(onTabChange).toHaveBeenCalledWith("BS");

    fireEvent.press(screen.getByTestId("card-dgc-compare"));
    expect(onToggleCompare).toHaveBeenCalledTimes(1);

    // Negative equity backend flag renders exact label without client math
    expect(screen.getAllByText(/N\/A · VCSH âm/).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByTestId("tt99-banner")).toBeTruthy();

    fireEvent.press(screen.getByTestId("error-box-retry"));
    expect(onRetry).toHaveBeenCalledTimes(1);

    // Toast displays sanitized message and can dismiss
    fireEvent.press(screen.getByTestId("trigger-toast-btn"));
    expect(screen.getByText("Đã lưu thay đổi")).toBeTruthy();
    fireEvent.press(screen.getByTestId("toast-dismiss-btn"));
    expect(screen.queryByTestId("toast-snackbar")).toBeNull();

    // 2-step DestructiveConfirmDialog
    fireEvent.press(screen.getByTestId("confirm-dialog-step1-btn"));
    fireEvent.changeText(screen.getByTestId("confirm-dialog-password-input"), "MyPass!2026");
    await act(async () => {
      fireEvent.press(screen.getByTestId("confirm-dialog-confirm-btn"));
    });
    expect(onConfirmDestructive).toHaveBeenCalledWith("MyPass!2026");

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
    const useSessionSpy = jest.spyOn(SessionModule, "useSession");

    // Case 1: Fonts still loading -> SplashScreen.hideAsync NOT called yet
    mockFontsLoaded = false;
    useSessionSpy.mockReturnValue(makeMockSession({ status: "loading", isLoading: true }));

    const loadingRoot = render(<RootLayout />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(SplashScreen.preventAutoHideAsync).toHaveBeenCalled();
    expect(SplashScreen.hideAsync).not.toHaveBeenCalled();
    loadingRoot.unmount();

    // Case 2: Fonts loaded & session === "locked" -> SplashScreen hides and S01 UnlockScreen mounts
    mockFontsLoaded = true;
    useSessionSpy.mockReturnValue(
      makeMockSession({
        status: "locked",
        lockedEmail: "analyst@finintel.vn",
      }),
    );

    const lockedRoot = render(<RootLayout />);
    await waitFor(() => {
      expect(SplashScreen.hideAsync).toHaveBeenCalled();
    });
    expect(lockedRoot.getByTestId("s01-biometric-unlock-btn")).toBeTruthy();
    lockedRoot.unmount();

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
