// @vitest-environment jsdom
import fs from "node:fs";
import path from "node:path";
import * as React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EChartsOption } from "echarts";

const capturedOptions: EChartsOption[] = [];

vi.mock("echarts/core", () => ({
  use: vi.fn(),
  init: (el: HTMLElement) => {
    const canvasStub = document.createElement("div");
    canvasStub.setAttribute("data-echarts-canvas", "true");
    el.appendChild(canvasStub);
    return {
      on: vi.fn(),
      off: vi.fn(),
      setOption: (opt: EChartsOption) => {
        capturedOptions.push(opt);
      },
      resize: vi.fn(),
      getDataURL: vi.fn(() => "data:image/png;base64,AA=="),
      getZr: () => ({ on: vi.fn(), off: vi.fn() }),
      containPixel: vi.fn(() => false),
      convertFromPixel: vi.fn(() => [0, 0]),
      dispose: () => {
        el.innerHTML = "";
      },
    };
  },
}));

import { CapitalStructureChart } from "@/components/charts/CapitalStructureChart";
import { CompareFivePillarChart } from "@/components/charts/CompareFivePillarChart";
import { ExplainWaterfallChart } from "@/components/charts/ExplainWaterfallChart";
import { GrowthComboChart } from "@/components/charts/GrowthComboChart";
import { HealthRadarChart } from "@/components/charts/HealthRadarChart";
import {
  TierReliabilityChart,
  WalkForwardCharts,
} from "@/components/charts/ModelCardCharts";
import { PeerBandChart } from "@/components/charts/PeerBandChart";
import { buildPriceOverlayOption } from "@/components/charts/PriceRiskOverlayChart";
import {
  buildScreenerScatterOption,
  DEFAULT_SCATTER_X_AXIS,
  DEFAULT_SCATTER_Y_AXIS,
  getScatterAxisMetric,
  getScatterPlottablePoints,
} from "@/components/charts/ScreenerScatterChart";
import { SectorBoxPlotChart } from "@/components/charts/SectorBoxPlotChart";
import { SectorHeatmapChart } from "@/components/charts/SectorHeatmapChart";
import { SectorTreemapChart } from "@/components/charts/SectorTreemapChart";
import { StressSectorBarChart } from "@/components/charts/StressSectorBarChart";
import { FinancialTable } from "@/components/financial/FinancialTable";
import * as echartsThemeModule from "@/lib/echarts-theme";
import { LIGHT_CHART_PALETTE } from "@/lib/echarts-theme";
import type { CompanyMarketOverlayResponse } from "@/lib/market-overlay-types";
import type {
  BenchmarkSummaryItem,
  PeerRankingItem,
  RiskTierReliabilityReportItem,
  ScreenerItem,
  SectorRiskItem,
  ShapExplanationItem,
  WalkForwardReportItem,
} from "@/types/api";

class MockResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}

const MALICIOUS_COMPANY =
  'CTCP <span data-audit-marker="xss">DummyCo</span> <img src=x onerror=alert(1)> \'A&B\'';
const MALICIOUS_SECTOR =
  'Ngành <span data-audit-marker="sector">DummySec</span> <img src=x onerror=alert(1)>';
const MALICIOUS_TICKER = 'DUM1"><img src=x onerror=alert(1)>';
const MALICIOUS_LABEL =
  'Chỉ tiêu <span data-audit-marker="metric">MetricX</span> <img src=x onerror=alert(1)>';

function assertTooltipHtmlEscaped(html: string, expectedPlainSubstring: string): void {
  expect(html.length).toBeGreaterThan(0);
  const sink = document.createElement("div");
  // Simulates ECharts 6.1.0 TooltipHTMLContent.prototype.setContent innerHTML assignment
  sink.innerHTML = html;
  expect(sink.querySelector("img")).toBeNull();
  expect(sink.querySelector("[onerror]")).toBeNull();
  expect(sink.querySelector("span[data-audit-marker]")).toBeNull();
  expect(sink.textContent).toContain(expectedPlainSubstring);
}

function getLatestTooltipFormatter(): (raw: unknown) => string {
  const latest = capturedOptions[capturedOptions.length - 1];
  expect(latest).toBeDefined();
  const tooltip = latest?.tooltip as { formatter?: (raw: unknown) => string } | undefined;
  expect(typeof tooltip?.formatter).toBe("function");
  return tooltip!.formatter!;
}

describe("Security Audit Group 3 — ECharts HTML Tooltip Escaping & Strict CSP", () => {
  beforeEach(() => {
    capturedOptions.length = 0;
    vi.stubGlobal("ResizeObserver", MockResizeObserver);
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("exports escapeTooltipHtml from echarts-theme escaping &, <, >, \", and '", () => {
    const escapeFn = (
      echartsThemeModule as unknown as {
        escapeTooltipHtml?: (val: string | number | null | undefined) => string;
      }
    ).escapeTooltipHtml;
    expect(typeof escapeFn).toBe("function");
    expect(escapeFn!(null)).toBe("");
    expect(escapeFn!(undefined)).toBe("");
    expect(escapeFn!(0)).toBe("0");
    expect(escapeFn!(`A & B <tag attr="1" single='2'>`)).toBe(
      "A &amp; B &lt;tag attr=&quot;1&quot; single=&#39;2&#39;&gt;",
    );
  });

  it("escapes company_name_vn, icb_name_level2, and ticker in ScreenerScatterChart tooltip", () => {
    const xMetric = getScatterAxisMetric(DEFAULT_SCATTER_X_AXIS);
    const yMetric = getScatterAxisMetric(DEFAULT_SCATTER_Y_AXIS);
    const items = [
      {
        issuer_id: "DUM1",
        ticker: MALICIOUS_TICKER,
        company_name_vn: MALICIOUS_COMPANY,
        exchange: "HOSE",
        icb_code_level2: "real-estate",
        icb_name_level2: MALICIOUS_SECTOR,
        period_end_date: "2025-12-31",
        altman_z_double_prime: 1.85,
        calibrated_distress_prob: 0.12,
        piotroski_f_score: 5,
        beneish_m8_score: -2.1,
        red_flag_count: 2,
        critical_red_flag_count: 1,
        risk_tier: "R3",
        risk_market_percentile: 74,
        relative_risk_lift: 1.4,
      } as unknown as ScreenerItem,
    ];
    const points = getScatterPlottablePoints(items, xMetric, yMetric);
    const option = buildScreenerScatterOption(
      points,
      xMetric,
      yMetric,
      LIGHT_CHART_PALETTE,
    );
    const formatter = (option.tooltip as { formatter: (raw: unknown) => string })
      .formatter;
    const html = formatter({ data: points[0] });

    assertTooltipHtmlEscaped(html, '<span data-audit-marker="xss">DummyCo</span>');
    assertTooltipHtmlEscaped(html, '<span data-audit-marker="sector">DummySec</span>');
    expect(html).toContain("&#39;A&amp;B&#39;");
  });

  it("escapes icb_name_level2 in SectorTreemapChart and SectorHeatmapChart tooltips", () => {
    const sectors: SectorRiskItem[] = [
      {
        icb_code_level2: "real-estate",
        icb_name_level2: MALICIOUS_SECTOR,
        issuer_count: 15,
        safe_zone_count: 8,
        grey_zone_count: 4,
        distress_zone_count: 3,
        median_distress_prob: 0.14,
        beneish_flagged_count: 2,
        high_red_flag_count: 4,
        avg_red_flags: 1.2,
        total_debt_sum: 25_000_000_000_000,
      },
    ];

    render(
      React.createElement(SectorTreemapChart, {
        sectors,
        onSelectSector: () => {},
      }),
    );
    const treemapFormatter = getLatestTooltipFormatter();
    const latestTreemapOpt = capturedOptions[capturedOptions.length - 1];
    const treemapSeries = (latestTreemapOpt.series as { data: unknown[] }[])[0];
    const treemapHtml = treemapFormatter({ data: treemapSeries.data[0] });
    assertTooltipHtmlEscaped(
      treemapHtml,
      '<span data-audit-marker="sector">DummySec</span>',
    );

    cleanup();
    capturedOptions.length = 0;

    render(
      React.createElement(SectorHeatmapChart, {
        sectors,
        onSelectSector: () => {},
      }),
    );
    const heatmapFormatter = getLatestTooltipFormatter();
    const heatmapHtml = heatmapFormatter([{ dataIndex: 0 }]);
    assertTooltipHtmlEscaped(
      heatmapHtml,
      '<span data-audit-marker="sector">DummySec</span>',
    );
  });

  it("escapes outlier peer company_name_vn, ticker, and metricLabel in SectorBoxPlotChart tooltip", () => {
    const peers: PeerRankingItem[] = [
      { ticker: "P1", company_name_vn: "Peer 1", value: 0.1, percentile_rank: 20 },
      { ticker: "P2", company_name_vn: "Peer 2", value: 0.11, percentile_rank: 40 },
      { ticker: "P3", company_name_vn: "Peer 3", value: 0.12, percentile_rank: 60 },
      { ticker: "P4", company_name_vn: "Peer 4", value: 0.13, percentile_rank: 80 },
      {
        ticker: MALICIOUS_TICKER,
        company_name_vn: MALICIOUS_COMPANY,
        value: 0.95,
        percentile_rank: 99,
      },
    ];

    render(
      React.createElement(SectorBoxPlotChart, {
        ticker: MALICIOUS_TICKER,
        metricLabel: MALICIOUS_LABEL,
        formatType: "PERCENT",
        companyValue: 0.12,
        peerP25: 0.1,
        peerMedian: 0.12,
        peerP75: 0.13,
        peerRanking: peers,
        peerGroupLevel: "ICB_LEVEL3",
        peerCount: 5,
      }),
    );

    const formatter = getLatestTooltipFormatter();
    const boxOpt = capturedOptions[capturedOptions.length - 1];
    const outlierSeries = (
      boxOpt.series as { name?: string; data?: unknown[] }[]
    ).find((s) => s.name === "Giá trị ngoại lai");
    expect(outlierSeries?.data?.length).toBe(1);

    const outlierHtml = formatter({
      seriesName: "Giá trị ngoại lai",
      data: outlierSeries!.data![0],
    });
    assertTooltipHtmlEscaped(
      outlierHtml,
      '<span data-audit-marker="xss">DummyCo</span>',
    );

    const companyHtml = formatter({ seriesName: MALICIOUS_TICKER });
    assertTooltipHtmlEscaped(companyHtml, "<img src=x onerror=alert(1)>");

    const boxHtml = formatter({ seriesName: "Phân phối ngành" });
    assertTooltipHtmlEscaped(
      boxHtml,
      '<span data-audit-marker="metric">MetricX</span>',
    );
  });

  it("escapes dynamic labels and tickers across ExplainWaterfall, FinancialTable, CapitalStructure, GrowthCombo, HealthRadar, PeerBand, StressSectorBar, CompareFivePillar, ModelCardCharts, and PriceRiskOverlay", () => {
    // 1. ExplainWaterfallChart
    const shap: ShapExplanationItem = {
      base_value: -2.1,
      prediction_score: -0.9,
      other_features_delta: 0.05,
      top_risk_increasing: [
        {
          feature: "debt_to_equity",
          display_name_vn: MALICIOUS_LABEL,
          shap_delta: 0.85,
          value: 2.4,
          peer_median: 0.9,
        },
      ],
      top_risk_decreasing: [],
    };
    render(React.createElement(ExplainWaterfallChart, { shap, distressProb: 0.22 }));
    assertTooltipHtmlEscaped(
      getLatestTooltipFormatter()([{ dataIndex: 0 }]),
      '<span data-audit-marker="metric">MetricX</span>',
    );
    cleanup();

    // 2. FinancialTable trend chart
    render(
      React.createElement(FinancialTable, {
        statementType: "INCOME_STATEMENT",
        periodType: "ANNUAL",
        periods: [
          {
            period_end_date: "2025-12-31",
            fiscal_year: 2025,
            fiscal_quarter: null,
            label: '2025 <img src=x onerror=alert(1)>',
            taxonomy_version: "TT200_2014",
            audit_status: "AUDITED",
          },
        ],
        rows: [
          {
            metric_id: "IS_NET_REVENUE",
            display_name_vn: MALICIOUS_LABEL,
            unit: "VND",
            is_total: true,
            comparable_across_taxonomy: true,
            sort_order: 1,
            tt200_code: "10",
            tt99_code: "10",
            values: { "2025-12-31": 120_000_000_000 },
          },
        ],
      }),
    );
    fireEvent.click(screen.getByText(MALICIOUS_LABEL));
    assertTooltipHtmlEscaped(
      getLatestTooltipFormatter()([{ dataIndex: 0 }]),
      '<span data-audit-marker="metric">MetricX</span>',
    );
    cleanup();

    // 3. CapitalStructureChart
    render(
      React.createElement(CapitalStructureChart, {
        ticker: MALICIOUS_TICKER,
        periodType: "ANNUAL",
        points: [
          {
            period_end_date: "2025-12-31",
            BS_TOTAL_ASSETS: 500_000_000_000,
            BS_TOTAL_LIABILITIES: 300_000_000_000,
            BS_TOTAL_EQUITY: 200_000_000_000,
            total_debt: 150_000_000_000,
          },
        ],
      }),
    );
    assertTooltipHtmlEscaped(
      getLatestTooltipFormatter()([{ dataIndex: 0 }]),
      "<img src=x onerror=alert(1)>",
    );
    cleanup();

    // 4. GrowthComboChart
    render(
      React.createElement(GrowthComboChart, {
        ticker: MALICIOUS_TICKER,
        globalPeriodType: "ANNUAL",
        localPeriodView: "Annual",
        points: [
          {
            period_end_date: "2025-12-31",
            IS_NET_REVENUE: 400_000_000_000,
            IS_NET_INCOME: 50_000_000_000,
            CF_OPERATING_CASH_FLOW: 60_000_000_000,
          },
        ],
      }),
    );
    assertTooltipHtmlEscaped(
      getLatestTooltipFormatter()([{ dataIndex: 0 }]),
      "<img src=x onerror=alert(1)>",
    );
    cleanup();

    // 5. HealthRadarChart & CompareFivePillarChart
    const summaryItems: BenchmarkSummaryItem[] = [
      {
        metric_name: "roe_total",
        display_name_vn: "ROE",
        category: "PROFITABILITY",
        format_type: "PERCENT",
        unit: "%",
        direction: "HIGHER_IS_BETTER",
        company_value: 0.18,
        peer_p25: 0.08,
        peer_median: 0.12,
        peer_p75: 0.2,
        percentile_rank: 72,
        peer_group_level: "ICB_LEVEL3",
        peer_count: 12,
      },
    ];
    render(
      React.createElement(HealthRadarChart, {
        ticker: MALICIOUS_TICKER,
        items: summaryItems,
      }),
    );
    assertTooltipHtmlEscaped(
      getLatestTooltipFormatter()({}),
      "<img src=x onerror=alert(1)>",
    );
    cleanup();

    render(
      React.createElement(CompareFivePillarChart, {
        companies: [{ ticker: `'${MALICIOUS_TICKER}'`, items: summaryItems }],
      }),
    );
    const comparePillarHtml = getLatestTooltipFormatter()([{ dataIndex: 0 }]);
    assertTooltipHtmlEscaped(comparePillarHtml, "<img src=x onerror=alert(1)>");
    expect(comparePillarHtml).toContain("&#39;");
    cleanup();

    // 6. PeerBandChart
    render(
      React.createElement(PeerBandChart, {
        metricLabel: MALICIOUS_LABEL,
        formatType: "PERCENT",
        periodType: "ANNUAL",
        ticker: MALICIOUS_TICKER,
        history: [
          {
            period_end_date: "2025-12-31",
            value: 0.15,
            peer_p25: 0.08,
            peer_median: 0.12,
            peer_p75: 0.19,
            percentile_rank: 68,
            peer_group_level: "ICB_LEVEL3",
            peer_count: 14,
          },
        ],
      }),
    );
    assertTooltipHtmlEscaped(
      getLatestTooltipFormatter()([{ dataIndex: 0 }]),
      "<img src=x onerror=alert(1)>",
    );
    cleanup();

    // 7. StressSectorBarChart
    render(
      React.createElement(StressSectorBarChart, {
        sectors: [
          {
            icb_code_level2: "real-estate",
            icb_name_level2: `'${MALICIOUS_SECTOR}'`,
            issuer_count: 10,
            total_debt_sum: 1_000_000_000_000,
            baseline_debt_at_risk_pct: 0.1,
            stressed_debt_at_risk_pct: 0.35,
            newly_distressed_count: 2,
          },
        ],
        selectedSectorCode: null,
        onToggleSector: () => {},
      }),
    );
    const stressHtml = getLatestTooltipFormatter()([{ dataIndex: 0 }]);
    assertTooltipHtmlEscaped(
      stressHtml,
      '<span data-audit-marker="sector">DummySec</span>',
    );
    expect(stressHtml).toContain("&#39;");
    cleanup();

    // 8. ModelCardCharts (WalkForwardCharts + TierReliabilityChart)
    const walkForward = {
      summary_all_oos: [
        {
          model: MALICIOUS_LABEL,
          n_clusters: 100,
          pooled_point: {
            roc_auc: 0.85,
            pr_auc: 0.42,
            brier_skill_score: 0.18,
            recall_at_top_10_percent: 0.55,
          },
          pooled_ci95: { roc_auc: [0.8, 0.9] },
          yearly_roc_auc_mean: 0.84,
          yearly_roc_auc_std: 0.02,
        },
      ],
      summary_true_unseen: [],
      per_year: [
        {
          year: 2025,
          models: {
            [MALICIOUS_LABEL]: {
              roc_auc: 0.85,
              pr_auc: 0.42,
              brier_skill_score: 0.18,
              recall_at_top_10_percent: 0.55,
            },
          },
          true_unseen_models: {},
        },
      ],
    } as unknown as WalkForwardReportItem;
    render(React.createElement(WalkForwardCharts, { walkForward }));
    const wfComparisonOpt = capturedOptions[capturedOptions.length - 2];
    const wfFormatter = (
      wfComparisonOpt?.tooltip as { formatter: (raw: unknown) => string }
    ).formatter;
    assertTooltipHtmlEscaped(
      wfFormatter([{ dataIndex: 0 }]),
      "Mô hình định lượng",
    );
    cleanup();

    const reliability = {
      evaluation_source: "WALK_FORWARD_OOS",
      is_monotone_non_decreasing: true,
      tiers: [
        {
          risk_tier: "R5",
          count: 40,
          share: 0.1,
          positive_count: 10,
          empirical_event_rate: 0.25,
          mean_predicted_pd: 0.23,
        },
      ],
    } as unknown as RiskTierReliabilityReportItem;
    render(React.createElement(TierReliabilityChart, { reliability }));
    expect(getLatestTooltipFormatter()([{ dataIndex: 0 }])).toContain("R5");
    cleanup();

    // 9. PriceRiskOverlayChart (buildPriceOverlayOption)
    const overlay = {
      ticker: "DUM1",
      price_series: [
        {
          trade_date: "2025-12-31",
          close_adj: 18_500,
          close_raw: 18_500,
          volume: 100_000,
          running_drawdown_pct: -12.4,
          market_cap_vnd: 5_000_000_000_000,
          pe_ttm: 11.2,
          pe_flag: "VALID",
          pb_ratio: 1.4,
          pb_flag: "VALID",
          shares_source: "FILING",
          merton_dtd: 2.3,
          naive_edf: 0.01,
          equity_volatility_1y: 0.32,
          dtd_flag: "VALID",
        },
      ],
      model_markers: [
        {
          marker_kind: "TIER_UPGRADE",
          period_end_date: "2025-09-30",
          disclosure_date: '2025-10-30"><img src=x onerror=alert(1)>',
          date_basis: "ACTUAL_DISCLOSURE",
          aligned_trade_date: "2025-12-31",
          close_adj_at_marker: 18_500,
          risk_tier: 'R5"><img src=x onerror=alert(1)>' as "R5",
          calibrated_distress_prob: 0.31,
          risk_market_percentile: 96,
          relative_risk_lift: 2.8,
          drawdowns: null,
        },
      ],
      regulatory_markers: [
        {
          event_type: MALICIOUS_LABEL,
          event_stage: MALICIOUS_SECTOR,
          event_date: "2025-12-31",
          aligned_trade_date: "2025-12-31",
          close_adj_at_marker: 18_500,
          drawdowns: null,
        },
      ],
      earliest_warning_summary: null,
      latest_valuation: null,
    } as unknown as CompanyMarketOverlayResponse;
    const overlayOpt = buildPriceOverlayOption(overlay, LIGHT_CHART_PALETTE);
    const overlayFormatter = (
      overlayOpt.tooltip as { formatter: (raw: unknown) => string }
    ).formatter;
    assertTooltipHtmlEscaped(
      overlayFormatter([{ axisValue: "2025-12-31" }]),
      "<img src=x onerror=alert(1)>",
    );
  });

  it("removes inline dangerouslySetInnerHTML from layout.tsx, moves theme-init to /theme-init.js, and enforces strict nonce/no-unsafe-inline CSP", async () => {
    const root = path.resolve(__dirname, "../..");
    const layoutSrc = fs.readFileSync(path.join(root, "src/app/layout.tsx"), "utf8");
    expect(layoutSrc).not.toContain("dangerouslySetInnerHTML");
    expect(layoutSrc).toContain("/theme-init.js");
    expect(layoutSrc).toContain("x-nonce");

    const themeInitPath = path.join(root, "public/theme-init.js");
    expect(fs.existsSync(themeInitPath)).toBe(true);
    const themeInitSrc = fs.readFileSync(themeInitPath, "utf8");
    expect(themeInitSrc).toContain("finintel:theme:v1");

    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, val: string) => {
        store.set(key, val);
      },
      removeItem: (key: string) => {
        store.delete(key);
      },
      clear: () => {
        store.clear();
      },
    });

    store.set("finintel:theme:v1", "dark");
    new Function(themeInitSrc)();
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");

    store.set("finintel:theme:v1", "light");
    new Function(themeInitSrc)();
    expect(document.documentElement.classList.contains("dark")).toBe(false);
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");

    const proxyPath = path.join(root, "src/proxy.ts");
    expect(fs.existsSync(proxyPath)).toBe(true);
    const proxySpec = ["@", "proxy"].join("/");
    const proxyMod = (await import(proxySpec)) as Record<string, unknown>;
    const buildCsp = proxyMod.buildContentSecurityPolicy as
      | ((nonce: string, options?: { isDev?: boolean }) => string)
      | undefined;
    const proxyFn = proxyMod.proxy as
      | ((req: import("next/server").NextRequest) => Response)
      | undefined;
    expect(typeof buildCsp).toBe("function");
    expect(typeof proxyFn).toBe("function");

    const { NextRequest } = await import("next/server");
    const res1 = proxyFn!(new NextRequest("http://localhost:3000/screener"));
    const res2 = proxyFn!(new NextRequest("http://localhost:3000/screener"));
    const csp1 = res1.headers.get("Content-Security-Policy") ?? "";
    const csp2 = res2.headers.get("Content-Security-Policy") ?? "";
    const forwardedNonce1 = res1.headers.get("x-middleware-request-x-nonce") ?? "";
    const forwardedNonce2 = res2.headers.get("x-middleware-request-x-nonce") ?? "";
    expect(forwardedNonce1.length).toBeGreaterThanOrEqual(24);
    expect(forwardedNonce1).not.toBe(forwardedNonce2);
    expect(csp1).toContain(`'nonce-${forwardedNonce1}'`);
    expect(csp1).toContain("script-src-attr 'none'");
    expect(csp1).not.toMatch(/script-src[^;]*'unsafe-inline'/);
    expect(csp1).not.toBe(csp2);

    const prodCsp = buildCsp!("test-nonce-123", { isDev: false });
    expect(prodCsp).toContain("default-src 'self'");
    expect(prodCsp).toContain("script-src 'self' 'nonce-test-nonce-123'");
    expect(prodCsp).toContain("script-src-attr 'none'");
    expect(prodCsp).not.toMatch(/script-src[^;]*'unsafe-inline'/);
    expect(prodCsp).not.toMatch(/script-src[^;]*'unsafe-eval'/);

    const nextConfigMod = await import("../../next.config");
    const nextHeaderRules = await nextConfigMod.default.headers!();
    const nextCspRules = nextHeaderRules.filter((rule) =>
      rule.headers.some((h) => h.key.toLowerCase() === "content-security-policy"),
    );
    const nextCspHeaders = nextCspRules
      .flatMap((rule) => rule.headers)
      .filter((h) => h.key.toLowerCase() === "content-security-policy")
      .map((h) => h.value);
    expect(nextCspHeaders.length).toBeGreaterThan(0);
    for (const rule of nextCspRules) {
      expect(rule.source).not.toBe("/:path*");
      expect(rule.source).not.toBe("/(.*)");
    }
    for (const cspVal of nextCspHeaders) {
      expect(cspVal).toContain("script-src 'self'");
      expect(cspVal).toContain("script-src-attr 'none'");
      expect(cspVal).not.toMatch(/script-src[^;]*'unsafe-inline'/);
    }

    const vercelJson = JSON.parse(
      fs.readFileSync(path.join(root, "vercel.json"), "utf8"),
    ) as {
      headers: { source: string; headers: { key: string; value: string }[] }[];
    };
    const vercelCspRules = vercelJson.headers.filter((rule) =>
      rule.headers.some((h) => h.key.toLowerCase() === "content-security-policy"),
    );
    const allCspValues = vercelCspRules
      .flatMap((rule) => rule.headers)
      .filter((h) => h.key.toLowerCase() === "content-security-policy")
      .map((h) => h.value);
    expect(allCspValues.length).toBeGreaterThan(0);
    for (const rule of vercelCspRules) {
      const re = new RegExp(`^${rule.source}$`);
      expect(re.test("/")).toBe(false);
      expect(re.test("/screener")).toBe(false);
      expect(re.test("/companies/HPG")).toBe(false);
    }
    expect(
      vercelCspRules.some((rule) => new RegExp(`^${rule.source}$`).test("/privacy")),
    ).toBe(true);
    expect(
      vercelCspRules.some((rule) => new RegExp(`^${rule.source}$`).test("/privacy.html")),
    ).toBe(true);
    expect(
      vercelCspRules.some((rule) => new RegExp(`^${rule.source}$`).test("/theme-init.js")),
    ).toBe(true);
    expect(
      vercelCspRules.some((rule) =>
        new RegExp(`^${rule.source}$`).test("/.well-known/assetlinks.json"),
      ),
    ).toBe(true);
    for (const cspVal of allCspValues) {
      expect(cspVal).toContain("script-src-attr 'none'");
      expect(cspVal).not.toMatch(/script-src[^;]*'unsafe-inline'/);
    }
  });
});
