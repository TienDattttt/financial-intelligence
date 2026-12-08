import fs from "node:fs";
import path from "node:path";
import React from "react";
import { AccessibilityInfo, Pressable, Text, View } from "react-native";
import { act, fireEvent, render, waitFor, within } from "@testing-library/react-native";

import type { RedFlagItem } from "@/api/queries/company";
import { Button } from "@/components/button";
import { RedFlagAccordionRow } from "@/components/red-flag-accordion-row";
import { ToastProvider, useToast } from "@/components/toast-snackbar";
import { ThemeProvider } from "@/theme/theme-context";

const MOBILE_ROOT = path.resolve(__dirname, "..");

const SAMPLE_FLAG: RedFlagItem = {
  period_end_date: "2026-03-31",
  flag_code: "RF_07_AUDIT_OR_FILING_WARNING",
  severity: "CRITICAL",
  flag_title_vn: "Cảnh báo kiểm toán ngoại trừ",
  explanation_text_vn: "BCTC ghi nhận ý kiến kiểm toán ngoại trừ tại kỳ báo cáo.",
  evidence_json: JSON.stringify({ BS_TOTAL_ASSETS: 5_000_000_000_000 }),
  filing_id: "FILING-MOTION-1",
};

function ToastHarness() {
  const { showToast, dismissToast } = useToast();
  return (
    <View>
      <Pressable
        testID="trigger-info-toast"
        onPress={() => showToast("Đã lưu thay đổi", "info")}
      >
        <Text>Info</Text>
      </Pressable>
      <Pressable
        testID="trigger-success-toast"
        onPress={() => showToast("Đồng bộ hoàn tất", "success")}
      >
        <Text>Success</Text>
      </Pressable>
      <Pressable
        testID="trigger-error-toast"
        onPress={() => showToast("Máy chủ tạm bận", "error")}
      >
        <Text>Error</Text>
      </Pressable>
      <Pressable testID="manual-dismiss-toast" onPress={dismissToast}>
        <Text>Dismiss</Text>
      </Pressable>
    </View>
  );
}

async function renderWithTheme(node: React.ReactElement) {
  const rendered = await render(<ThemeProvider initialPreference="light">{node}</ThemeProvider>);
  await act(async () => {
    await Promise.resolve();
  });
  return rendered;
}

describe("Motion Craft: Button, ToastSnackbar, and RedFlagAccordionRow", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled").mockResolvedValue(false);
    jest
      .spyOn(AccessibilityInfo, "addEventListener")
      .mockReturnValue({ remove: jest.fn() } as unknown as ReturnType<
        typeof AccessibilityInfo.addEventListener
      >);
  });

  afterEach(() => {
    jest.useRealTimers();
    jest.restoreAllMocks();
  });

  describe("Button press feedback", () => {
    it("renders with testID, handles pressIn/pressOut and triggers onPress cleanly", async () => {
      const onPress = jest.fn();
      const screen = await renderWithTheme(
        <View style={{ flexDirection: "row" }}>
          <Button
            testID="motion-btn-primary"
            title="Áp dụng"
            onPress={onPress}
            fullWidth
            style={{ flex: 1 }}
          />
        </View>,
      );

      const btn = screen.getByTestId("motion-btn-primary");
      expect(btn.props.accessibilityRole).toBe("button");
      expect(btn.props.accessibilityState).toMatchObject({
        disabled: false,
        busy: false,
      });

      await fireEvent(btn, "pressIn");
      await fireEvent(btn, "pressOut");
      await fireEvent.press(btn);
      expect(onPress).toHaveBeenCalledTimes(1);

      // Press in and unmount mid-animation -> cancelAnimation cleans up without throwing
      await fireEvent(btn, "pressIn");
      await expect(screen.unmount()).resolves.toBeUndefined();
    });

    it("blocks press when disabled or loading", async () => {
      const onPress = jest.fn();
      const screen = await renderWithTheme(
        <View>
          <Button
            testID="motion-btn-disabled"
            title="Bị khóa"
            disabled
            onPress={onPress}
          />
          <Button
            testID="motion-btn-loading"
            title="Đang xử lý"
            loading
            onPress={onPress}
          />
        </View>,
      );

      const disabledBtn = screen.getByTestId("motion-btn-disabled");
      const loadingBtn = screen.getByTestId("motion-btn-loading");

      expect(disabledBtn.props.accessibilityState).toMatchObject({
        disabled: true,
        busy: false,
      });
      expect(loadingBtn.props.accessibilityState).toMatchObject({
        disabled: true,
        busy: true,
      });

      await fireEvent(disabledBtn, "pressIn");
      await fireEvent(disabledBtn, "pressOut");
      await fireEvent.press(disabledBtn);

      await fireEvent(loadingBtn, "pressIn");
      await fireEvent(loadingBtn, "pressOut");
      await fireEvent.press(loadingBtn);

      expect(onPress).not.toHaveBeenCalled();
      await screen.unmount();
    });

    it("supports reduced-motion path cleanly without throwing", async () => {
      jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled").mockResolvedValue(true);
      const onPress = jest.fn();

      const screen = await renderWithTheme(
        <Button testID="motion-btn-reduced" title="Xác nhận" onPress={onPress} />,
      );

      const btn = screen.getByTestId("motion-btn-reduced");
      await fireEvent(btn, "pressIn");
      await fireEvent(btn, "pressOut");
      await fireEvent.press(btn);

      expect(onPress).toHaveBeenCalledTimes(1);
      await screen.unmount();
    });
  });

  describe("ToastProvider & ToastSnackbar entrance and timer hygiene", () => {
    it("displays toast entrance, replaces active toast, and dismisses manually with zero timer leaks", async () => {
      jest.useFakeTimers();
      const setTimeoutSpy = jest.spyOn(global, "setTimeout");
      const clearTimeoutSpy = jest.spyOn(global, "clearTimeout");

      const screen = await renderWithTheme(
        <ToastProvider>
          <ToastHarness />
        </ToastProvider>,
      );

      expect(screen.queryByTestId("toast-snackbar")).toBeNull();
      const getToastTimerHandles = () =>
        setTimeoutSpy.mock.calls
          .map((call, idx) => ({ delay: call[1], result: setTimeoutSpy.mock.results[idx]?.value }))
          .filter((entry) => entry.delay === 3200)
          .map((entry) => entry.result);

      expect(getToastTimerHandles()).toHaveLength(0);

      await fireEvent.press(screen.getByTestId("trigger-info-toast"));
      const snackbar = screen.getByTestId("toast-snackbar");
      expect(snackbar.props.accessibilityRole).toBe("alert");
      expect(snackbar.props.accessibilityLiveRegion).toBe("polite");
      expect(within(snackbar).getByText("Đã lưu thay đổi")).toBeTruthy();

      const handlesAfterFirst = getToastTimerHandles();
      expect(handlesAfterFirst).toHaveLength(1);

      // Replacing active toast clears previous timer and schedules a single fresh timer
      await fireEvent.press(screen.getByTestId("trigger-error-toast"));
      expect(within(screen.getByTestId("toast-snackbar")).getByText("Máy chủ tạm bận")).toBeTruthy();
      expect(clearTimeoutSpy).toHaveBeenCalledWith(handlesAfterFirst[0]);

      const handlesAfterSecond = getToastTimerHandles();
      expect(handlesAfterSecond).toHaveLength(2);

      // Manual dismiss removes snackbar and cancels pending auto-dismiss timer
      await fireEvent.press(screen.getByTestId("toast-dismiss-btn"));
      expect(screen.queryByTestId("toast-snackbar")).toBeNull();
      expect(clearTimeoutSpy).toHaveBeenCalledWith(handlesAfterSecond[1]);

      await act(async () => {
        jest.advanceTimersByTime(5000);
      });
      expect(screen.queryByTestId("toast-snackbar")).toBeNull();

      await screen.unmount();
    });

    it("auto-dismisses after 3200ms and clears timers on unmount with zero leaks", async () => {
      jest.useFakeTimers();
      const setTimeoutSpy = jest.spyOn(global, "setTimeout");
      const clearTimeoutSpy = jest.spyOn(global, "clearTimeout");

      const screen = await renderWithTheme(
        <ToastProvider>
          <ToastHarness />
        </ToastProvider>,
      );

      await fireEvent.press(screen.getByTestId("trigger-success-toast"));
      expect(within(screen.getByTestId("toast-snackbar")).getByText("Đồng bộ hoàn tất")).toBeTruthy();

      await act(async () => {
        jest.advanceTimersByTime(3199);
      });
      expect(screen.getByTestId("toast-snackbar")).toBeTruthy();

      await act(async () => {
        jest.advanceTimersByTime(1);
      });
      expect(screen.queryByTestId("toast-snackbar")).toBeNull();

      // Trigger another toast and unmount before auto-dismiss -> timer handle is cleared
      await fireEvent.press(screen.getByTestId("trigger-info-toast"));
      const toastTimers = setTimeoutSpy.mock.calls
        .map((call, idx) => ({ delay: call[1], result: setTimeoutSpy.mock.results[idx]?.value }))
        .filter((entry) => entry.delay === 3200);
      expect(toastTimers).toHaveLength(2);
      const pendingHandle = toastTimers[1].result;

      await screen.unmount();
      expect(clearTimeoutSpy).toHaveBeenCalledWith(pendingHandle);

      // Advancing past 3200ms after unmount does not trigger any state update or error
      await act(async () => {
        jest.advanceTimersByTime(4000);
      });
    });

    it("snaps toast entrance cleanly when reducedMotion is enabled", async () => {
      jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled").mockResolvedValue(true);

      const screen = await renderWithTheme(
        <ToastProvider>
          <ToastHarness />
        </ToastProvider>,
      );

      await fireEvent.press(screen.getByTestId("trigger-success-toast"));
      await waitFor(() => {
        expect(screen.getByTestId("toast-snackbar")).toBeTruthy();
      });
      expect(within(screen.getByTestId("toast-snackbar")).getByText("Đồng bộ hoàn tất")).toBeTruthy();

      await fireEvent.press(screen.getByTestId("manual-dismiss-toast"));
      expect(screen.queryByTestId("toast-snackbar")).toBeNull();
      await screen.unmount();
    });
  });

  describe("RedFlagAccordionRow chevron motion & accessibility", () => {
    it("toggles expanded state, updates accessibilityState.expanded, and triggers source drawer callback", async () => {
      const onInspectSource = jest.fn();
      const screen = await renderWithTheme(
        <RedFlagAccordionRow
          testID="motion-rf-row"
          flag={SAMPLE_FLAG}
          onInspectSource={onInspectSource}
        />,
      );

      const toggleBtn = screen.getByTestId("motion-rf-row-toggle");
      expect(toggleBtn.props.accessibilityState).toMatchObject({ expanded: false });
      expect(screen.queryByTestId("motion-rf-row-body")).toBeNull();

      // Expand
      await fireEvent.press(toggleBtn);
      expect(screen.getByTestId("motion-rf-row-toggle").props.accessibilityState).toMatchObject({
        expanded: true,
      });
      expect(screen.getByTestId("motion-rf-row-body")).toBeTruthy();

      // Inspect source
      await fireEvent.press(screen.getByTestId("motion-rf-row-source-btn"));
      expect(onInspectSource).toHaveBeenCalledTimes(1);
      expect(onInspectSource).toHaveBeenCalledWith(SAMPLE_FLAG);

      // Collapse
      await fireEvent.press(screen.getByTestId("motion-rf-row-toggle"));
      expect(screen.getByTestId("motion-rf-row-toggle").props.accessibilityState).toMatchObject({
        expanded: false,
      });
      expect(screen.queryByTestId("motion-rf-row-body")).toBeNull();

      await screen.unmount();
    });

    it("supports defaultExpanded and reduced-motion path cleanly without throwing", async () => {
      jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled").mockResolvedValue(true);
      const onInspectSource = jest.fn();

      const screen = await renderWithTheme(
        <RedFlagAccordionRow
          testID="motion-rf-reduced"
          flag={SAMPLE_FLAG}
          defaultExpanded
          onInspectSource={onInspectSource}
        />,
      );

      const toggleBtn = screen.getByTestId("motion-rf-reduced-toggle");
      expect(toggleBtn.props.accessibilityState).toMatchObject({ expanded: true });
      expect(screen.getByTestId("motion-rf-reduced-body")).toBeTruthy();

      await fireEvent.press(toggleBtn);
      expect(screen.getByTestId("motion-rf-reduced-toggle").props.accessibilityState).toMatchObject({
        expanded: false,
      });
      expect(screen.queryByTestId("motion-rf-reduced-body")).toBeNull();

      await fireEvent.press(toggleBtn);
      expect(screen.getByTestId("motion-rf-reduced-toggle").props.accessibilityState).toMatchObject({
        expanded: true,
      });

      await screen.unmount();
    });
  });

  it("enforces SDK 53 Reanimated ~3.17.4 constraints, <= 1,000 LOC, and zero hex colors", () => {
    const editedFiles = [
      "src/components/button.tsx",
      "src/components/toast-snackbar.tsx",
      "src/components/red-flag-accordion-row.tsx",
    ];
    const hexRegex = /#[0-9a-fA-F]{3,8}\b/;

    for (const relPath of editedFiles) {
      const fullPath = path.join(MOBILE_ROOT, relPath);
      const src = fs.readFileSync(fullPath, "utf8");
      expect(src.split(/\r?\n/).length).toBeLessThanOrEqual(1000);
      expect(src).not.toMatch(hexRegex);
      expect(src).not.toMatch(/transitionProperty|cubicBezier|scheduleOnRN|react-native-worklets/);
      expect(src).toContain("useReducedMotion");
      expect(src).toContain("cancelAnimation");
    }
  });

  it("registers only one root reduceMotionChanged listener across multiple consumers and nested ThemeProviders", async () => {
    const addListenerSpy = jest.spyOn(AccessibilityInfo, "addEventListener");
    const isReduceSpy = jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled");

    const screen = await renderWithTheme(
      <View>
        <Button testID="rm-btn-1" title="Một" onPress={jest.fn()} />
        <Button testID="rm-btn-2" title="Hai" onPress={jest.fn()} />
        <RedFlagAccordionRow
          testID="rm-rf-1"
          flag={SAMPLE_FLAG}
          onInspectSource={jest.fn()}
        />
        <ThemeProvider initialPreference="light">
          <Button testID="rm-btn-nested" title="Lồng nhau" onPress={jest.fn()} />
        </ThemeProvider>
      </View>,
    );

    expect(addListenerSpy).toHaveBeenCalledTimes(1);
    expect(isReduceSpy).toHaveBeenCalledTimes(1);
    await screen.unmount();
  });
});
