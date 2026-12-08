import React from "react";
import { View } from "react-native";
import { fireEvent, render } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { NetworkProvider } from "@/cache/network-context";
import { ToastProvider } from "@/components";
import {
  SCATTER_METRICS,
  SCATTER_PLOT_HEIGHT,
  computeScatterPlotData,
} from "@/components/charts/screener-scatter-shared";
import { ScreenerScatterSkia } from "@/components/charts/screener-scatter-skia";
import { ScreenerScatterSkia as ScreenerScatterSkiaWeb } from "@/components/charts/screener-scatter-skia.web";
import { GlobalContextProvider } from "@/context/global-context";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { ThemeProvider } from "@/theme/theme-context";
import { DARK_COLORS, LIGHT_COLORS } from "@/theme/tokens.generated";
import type { components } from "@/types/api.generated";

jest.mock("expo-router", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn(), setParams: jest.fn() }),
  usePathname: () => "/(tabs)/screener",
  useLocalSearchParams: () => ({}),
}));

jest.mock("expo-haptics", () => ({
  ImpactFeedbackStyle: { Light: "light", Medium: "medium", Heavy: "heavy" },
  NotificationFeedbackType: { Success: "success", Warning: "warning", Error: "error" },
  selectionAsync: jest.fn(async () => undefined),
  impactAsync: jest.fn(async () => undefined),
  notificationAsync: jest.fn(async () => undefined),
}));

jest.mock("@react-native-community/netinfo", () => ({
  __esModule: true,
  NetInfoStateType: { unknown: "unknown", none: "none", cellular: "cellular", wifi: "wifi", other: "other" },
  default: {
    addEventListener: jest.fn(() => jest.fn()),
    fetch: jest.fn(async () => ({
      type: "wifi",
      isConnected: true,
      isInternetReachable: true,
      details: { isConnectionExpensive: false },
    })),
  },
}));

jest.mock("@shopify/react-native-skia", () => {
  const ReactActual = require("react") as typeof import("react");
  const { View: RNView } = require("react-native");
  const makeMockNode = (name: string) =>
    function SkiaMockNode(props: Record<string, unknown>) {
      return ReactActual.createElement(RNView, {
        ...props,
        testID: (props.testID as string | undefined) ?? `skia-${name}`,
      });
    };
  return {
    Canvas: makeMockNode("canvas"),
    Circle: makeMockNode("circle"),
    Line: makeMockNode("line"),
    RoundedRect: makeMockNode("rounded-rect"),
    Group: makeMockNode("group"),
    vec: (x: number, y: number) => ({ x, y }),
  };
});

type ScreenerItem = components["schemas"]["ScreenerItem"];

function makeScreenerItem(overrides: Partial<ScreenerItem> & { ticker: string }): ScreenerItem {
  return {
    issuer_id: `id-${overrides.ticker}`,
    company_name_vn: `Công ty ${overrides.ticker}`,
    exchange: "HOSE",
    accounting_regime: "CORPORATE",
    icb_code_level2: "1300",
    icb_name_level2: "Hóa chất",
    statement_scope: "CONSOLIDATED",
    period_type: "QUARTER",
    period_end_date: "2026-03-31",
    roe_total: 0.184,
    roe_total_flag: null,
    debt_to_equity: 0.72,
    red_flag_count: 1,
    critical_red_flag_count: 0,
    altman_z_double_prime: 4.25,
    altman_zone: "SAFE_ZONE",
    piotroski_f_score: 7,
    beneish_m8_score: -2.35,
    beneish_flag: "VALID",
    calibrated_distress_prob: 0.042,
    risk_tier: "R2",
    ...overrides,
  };
}

const CALIBRATED_ITEMS: ScreenerItem[] = [
  makeScreenerItem({
    ticker: "DGC",
    company_name_vn: "Tập đoàn Hóa chất Đức Giang",
    risk_tier: "R1",
    calibrated_distress_prob: 0.015,
    altman_z_double_prime: 6.4,
    piotroski_f_score: 8,
  }),
  makeScreenerItem({
    ticker: "HPG",
    risk_tier: "R2",
    calibrated_distress_prob: 0.048,
    altman_z_double_prime: 3.1,
    piotroski_f_score: 7,
  }),
  makeScreenerItem({
    ticker: "NEG",
    risk_tier: "R5",
    calibrated_distress_prob: 0.412,
    altman_z_double_prime: -1.4,
    piotroski_f_score: 2,
    critical_red_flag_count: 2,
  }),
  makeScreenerItem({
    ticker: "MIS",
    risk_tier: "R3",
    calibrated_distress_prob: 0.125,
    altman_z_double_prime: 1.85,
    piotroski_f_score: 5,
  }),
];

const OOS_FALLBACK_ITEMS: ScreenerItem[] = [
  makeScreenerItem({
    ticker: "SAFE1",
    calibrated_distress_prob: null,
    risk_tier: null,
    altman_zone: "SAFE_ZONE",
    altman_z_double_prime: 5.2,
    piotroski_f_score: 8,
  }),
  makeScreenerItem({
    ticker: "GREY1",
    calibrated_distress_prob: null,
    risk_tier: null,
    altman_zone: "GREY_ZONE",
    altman_z_double_prime: 1.9,
    piotroski_f_score: 5,
  }),
  makeScreenerItem({
    ticker: "DIST1",
    calibrated_distress_prob: null,
    risk_tier: null,
    altman_zone: "DISTRESS_ZONE",
    altman_z_double_prime: -1.1,
    piotroski_f_score: 2,
  }),
];

async function renderWithProviders(ui: React.ReactElement, theme: "light" | "dark" = "light") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  return await render(
    <ThemeProvider initialPreference={theme}>
      <GlobalContextProvider>
        <NetworkProvider>
          <QueryClientProvider client={client}>
            <ToastProvider>
              <OverlayProvider>{ui}</OverlayProvider>
            </ToastProvider>
          </QueryClientProvider>
        </NetworkProvider>
      </GlobalContextProvider>
    </ThemeProvider>,
  );
}

type JsonTreeNode = {
  type?: string;
  props?: Record<string, unknown>;
  children?: (JsonTreeNode | string)[] | null;
};

function findJsonNodesByType(
  root: unknown,
  nodeType: string,
): JsonTreeNode[] {
  const out: JsonTreeNode[] = [];
  const visit = (node: unknown) => {
    if (!node || typeof node !== "object") return;
    if (Array.isArray(node)) {
      for (const item of node) visit(item);
      return;
    }
    const el = node as JsonTreeNode;
    if (el.type === nodeType) {
      out.push(el);
    }
    if (Array.isArray(el.children)) {
      for (const child of el.children) visit(child);
    }
  };
  visit(root);
  return out;
}

describe("S06 ScreenerScatterSkia & ScreenerScatterSkiaWeb", () => {
  it("binds ScreenerScatterSkia point colors strictly to Light and Dark risk theme tokens and supports spatial tap hit-testing", async () => {
    const onSelectTicker = jest.fn();
    const lightView = await renderWithProviders(
      <ScreenerScatterSkia
        testID="scatter-theme-test"
        items={CALIBRATED_ITEMS}
        onSelectTicker={onSelectTicker}
      />,
      "light",
    );

    const lightCircles = lightView.getAllByTestId("skia-circle");
    expect(lightCircles.length).toBeGreaterThanOrEqual(4);
    const lightColors = lightCircles.map((c) => c.props.color);
    expect(lightColors).toContain(LIGHT_COLORS.risk.low);
    expect(lightColors).toContain(LIGHT_COLORS.risk.high);

    const firstCircle = lightCircles[0];
    await fireEvent.press(lightView.getByTestId("scatter-theme-test-canvas-press"), {
      nativeEvent: { locationX: firstCircle.props.cx, locationY: firstCircle.props.cy },
    });
    expect(lightView.getByTestId("scatter-selected-card")).toBeTruthy();
    await fireEvent.press(lightView.getByTestId("scatter-open-company-btn"));
    expect(onSelectTicker).toHaveBeenCalledWith("DGC");

    const darkView = await renderWithProviders(
      <ScreenerScatterSkia
        testID="scatter-theme-test"
        items={CALIBRATED_ITEMS}
        onSelectTicker={jest.fn()}
      />,
      "dark",
    );
    const darkCircles = darkView.getAllByTestId("skia-circle");
    const darkColors = darkCircles.map((c) => c.props.color);
    expect(darkColors).toContain(DARK_COLORS.risk.low);
    expect(darkColors).toContain(DARK_COLORS.risk.high);
  });

  it("switches ScreenerScatterSkia to Piotroski F-Score Y-axis and altman_zone colors when calibrated_distress_prob is null across snapshot", async () => {
    const calibratedGrid = computeScatterPlotData(
      CALIBRATED_ITEMS,
      "altman_z_double_prime",
      327,
      SCATTER_PLOT_HEIGHT,
      LIGHT_COLORS,
    );
    expect(calibratedGrid.yMode).toBe("distress_prob");
    expect(calibratedGrid.yTicks.map((t) => t.label)).toEqual(["0%", "50%", "100%"]);
    expect(calibratedGrid.legendItems.map((l) => l.label)).toEqual([
      "R1",
      "R2",
      "R3",
      "R4",
      "R5",
    ]);
    expect(calibratedGrid.legendItems.map((l) => l.color)).toEqual([
      LIGHT_COLORS.quintile.q5,
      LIGHT_COLORS.quintile.q4,
      LIGHT_COLORS.risk.mid,
      LIGHT_COLORS.quintile.q2,
      LIGHT_COLORS.quintile.q1,
    ]);
    // Altman Z″ threshold reference lines (1,10 & 2,60) are projected
    expect(calibratedGrid.referenceLines.map((r) => r.label)).toEqual(["1,10", "2,60"]);

    const fallbackGrid = computeScatterPlotData(
      OOS_FALLBACK_ITEMS,
      "altman_z_double_prime",
      327,
      SCATTER_PLOT_HEIGHT,
      LIGHT_COLORS,
    );
    expect(fallbackGrid.yMode).toBe("piotroski_f_score");
    expect(fallbackGrid.points).toHaveLength(3);
    expect(fallbackGrid.metricMeta.axisTitle).toContain("Trục Y: Piotroski F-Score (0 → 9)");
    expect(fallbackGrid.yTicks.map((t) => t.label)).toEqual(["0", "5", "9"]);
    expect(fallbackGrid.points.map((pt) => pt.color)).toEqual([
      LIGHT_COLORS.risk.low,
      LIGHT_COLORS.risk.mid,
      LIGHT_COLORS.risk.high,
    ]);
    expect(fallbackGrid.legendItems.map((l) => l.label)).toEqual([
      "Vùng an toàn",
      "Vùng xám",
      "Vùng nguy cơ",
    ]);

    const fallbackView = await renderWithProviders(
      <ScreenerScatterSkia
        testID="scatter-fallback-test"
        items={OOS_FALLBACK_ITEMS}
        onSelectTicker={jest.fn()}
      />,
    );
    expect(fallbackView.getByText(/Trục Y: Piotroski F-Score \(0 → 9\)/)).toBeTruthy();
    expect(fallbackView.getByText("Vùng an toàn")).toBeTruthy();
    expect(fallbackView.getByText("Vùng xám")).toBeTruthy();
    expect(fallbackView.getByText("Vùng nguy cơ")).toBeTruthy();

    const circles = fallbackView.getAllByTestId("skia-circle");
    expect(circles.length).toBe(3);
    await fireEvent.press(fallbackView.getByTestId("scatter-fallback-test-canvas-press"), {
      nativeEvent: { locationX: circles[0].props.cx, locationY: circles[0].props.cy },
    });
    expect(fallbackView.getByText("F-Score: 8/9")).toBeTruthy();
  });

  it("supports Web DOM clientX/clientY hit-testing and OOS F-Score fallback rendering on ScreenerScatterSkiaWeb", async () => {
    const onSelectTicker = jest.fn();
    const webView = await renderWithProviders(
      <ScreenerScatterSkiaWeb
        testID="scatter-web-test"
        items={CALIBRATED_ITEMS}
        onSelectTicker={onSelectTicker}
      />,
    );

    const expectedCalibratedGrid = computeScatterPlotData(
      CALIBRATED_ITEMS,
      "altman_z_double_prime",
      327,
      SCATTER_PLOT_HEIGHT,
      LIGHT_COLORS,
    );
    const svgCircles = findJsonNodesByType(webView.root, "RNSVGCircle");
    expect(svgCircles.length).toBeGreaterThanOrEqual(CALIBRATED_ITEMS.length);
    const dgcPt = expectedCalibratedGrid.points.find((pt) => pt.item.ticker === "DGC");
    expect(dgcPt).toBeDefined();
    const cx = dgcPt!.cx;
    const cy = dgcPt!.cy;

    await fireEvent(webView.getByTestId("scatter-web-test-canvas-press"), "press", {
      nativeEvent: {},
      clientX: 100 + cx,
      clientY: 200 + cy,
      currentTarget: {
        getBoundingClientRect: () => ({ left: 100, top: 200 }),
      },
    });

    expect(webView.getByTestId("scatter-selected-card")).toBeTruthy();
    await fireEvent.press(webView.getByTestId("scatter-open-company-btn"));
    expect(onSelectTicker).toHaveBeenCalledWith("DGC");

    // Direct Web OOS fallback test
    const webOosView = await renderWithProviders(
      <ScreenerScatterSkiaWeb
        testID="scatter-web-oos-test"
        items={OOS_FALLBACK_ITEMS}
        onSelectTicker={jest.fn()}
      />,
    );
    expect(webOosView.getByText(/Trục Y: Piotroski F-Score \(0 → 9\)/)).toBeTruthy();
    expect(webOosView.getByText("Vùng an toàn")).toBeTruthy();
    expect(webOosView.getByText("Vùng xám")).toBeTruthy();
    expect(webOosView.getByText("Vùng nguy cơ")).toBeTruthy();

    const expectedOosGrid = computeScatterPlotData(
      OOS_FALLBACK_ITEMS,
      "altman_z_double_prime",
      327,
      SCATTER_PLOT_HEIGHT,
      LIGHT_COLORS,
    );
    const oosSafePt = expectedOosGrid.points.find((pt) => pt.color === LIGHT_COLORS.risk.low);
    expect(oosSafePt).toBeDefined();
    await fireEvent.press(webOosView.getByTestId("scatter-web-oos-test-canvas-press"), {
      nativeEvent: {
        locationX: oosSafePt!.cx,
        locationY: oosSafePt!.cy,
      },
    });
    expect(webOosView.getByText("F-Score: 8/9")).toBeTruthy();
  });

  it("supports 18 selectable metrics on both X and Y axes, X ⇄ Y axis swap, dashed reference thresholds, and enriched inspect card", async () => {
    expect(SCATTER_METRICS).toHaveLength(18);

    const enrichedItems: ScreenerItem[] = [
      makeScreenerItem({
        ticker: "FPT",
        company_name_vn: "Công ty Cổ phần FPT",
        icb_name_level2: "Công nghệ thông tin",
        risk_tier: "R1",
        calibrated_distress_prob: 0.012,
        altman_z_double_prime: 7.1,
        beneish_m8_score: -2.4,
        piotroski_f_score: 8,
        risk_market_percentile: 8.5,
        relative_risk_lift: 0.2,
        red_flag_count: 1,
      }),
    ];

    const mScoreVsFScore = computeScatterPlotData(
      enrichedItems,
      "beneish_m8_score",
      327,
      SCATTER_PLOT_HEIGHT,
      LIGHT_COLORS,
      "piotroski_f_score",
    );
    expect(mScoreVsFScore.referenceLines.map((r) => r.label)).toEqual(["−1,78", "F=4", "F=7"]);

    const view = await renderWithProviders(
      <ScreenerScatterSkia
        testID="scatter-18-test"
        items={enrichedItems}
        onSelectTicker={jest.fn()}
      />,
    );

    // Default X is Altman Z″ with 1,10 and 2,60 reference labels visible
    expect(view.getByText("1,10")).toBeTruthy();
    expect(view.getByText("2,60")).toBeTruthy();

    // Tap circle -> inspect card shows sector, Top % / An toàn %, × nền, and red flags
    const circles = view.getAllByTestId("skia-circle");
    await fireEvent.press(view.getByTestId("scatter-18-test-canvas-press"), {
      nativeEvent: { locationX: circles[0].props.cx, locationY: circles[0].props.cy },
    });
    expect(view.getByText("Công nghệ thông tin")).toBeTruthy();
    expect(view.getByText("0,2× nền")).toBeTruthy();
    expect(view.getByText("1 cờ đỏ")).toBeTruthy();

    // Switch editing axis to Y -> pick Piotroski F-Score -> verify F=4 and F=7 reference lines
    await fireEvent.press(view.getByTestId("scatter-axis-y-btn"));
    await fireEvent.press(view.getByTestId("scatter-y-metric-piotroski_f_score"));
    expect(view.getByText("F=4")).toBeTruthy();
    expect(view.getByText("F=7")).toBeTruthy();

    // Swap X ⇄ Y axes
    await fireEvent.press(view.getByTestId("scatter-swap-axes-btn"));
    expect(view.getByText("X: Piotroski F-Score")).toBeTruthy();
    expect(view.getByText("Y: Altman Z″")).toBeTruthy();
  });
});
