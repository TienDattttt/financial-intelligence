import { describe, expect, it } from "vitest";
import {
  buildLightweightPriceSeries,
  computeLightweightVisibleRange,
  formatCompactVolumeVi,
  normalizeLightweightTimeToIso,
} from "@/components/charts/LightweightPriceCanvas";
import {
  applyChartThemeDefaults,
  DARK_CHART_PALETTE,
  LIGHT_CHART_PALETTE,
} from "@/lib/echarts-theme";
import type { CompanyMarketOverlayResponse } from "@/lib/market-overlay-types";

const sampleOverlay: CompanyMarketOverlayResponse = {
  snapshot_id: "snap_perf",
  issuer_id: "iss_hpg",
  ticker: "HPG",
  as_of: "2026-11-20",
  latest_valuation: null,
  price_series: [
    {
      trade_date: "2026-11-20",
      close_adj: 27_500,
      close_raw: 27_500,
      volume: 18_400_000,
      shares_outstanding_market: 6_396_250_200,
      running_drawdown_pct: -5.2,
      drawdown_from_first_warning_pct: null,
      market_cap_vnd: 175_896_880_500_000,
      pe_ttm: 14.1,
      pb_ratio: 1.65,
      pe_flag: "VALID",
      pb_flag: "VALID",
      shares_source: "SHARES_OUTSTANDING_MARKET",
    },
    {
      trade_date: "2023-05-10",
      close_adj: 18_000,
      close_raw: 21_500,
      volume: 12_100_000,
      shares_outstanding_market: 5_814_785_700,
      running_drawdown_pct: -22.0,
      drawdown_from_first_warning_pct: 0,
      market_cap_vnd: 125_017_892_550_000,
      pe_ttm: 20.5,
      pb_ratio: 1.32,
      pe_flag: "VALID",
      pb_flag: "VALID",
      shares_source: "SHARES_OUTSTANDING_MARKET",
    },
    {
      trade_date: "2024-08-15",
      close_adj: 25_000,
      close_raw: 25_000,
      volume: 9_800_000,
      shares_outstanding_market: 6_396_250_200,
      running_drawdown_pct: -10.5,
      drawdown_from_first_warning_pct: 38.9,
      market_cap_vnd: 159_906_255_000_000,
      pe_ttm: 15.2,
      pb_ratio: 1.5,
      pe_flag: "VALID",
      pb_flag: "VALID",
      shares_source: "SHARES_OUTSTANDING_MARKET",
    },
  ],
  model_markers: [
    {
      marker_type: "MODEL_RISK_TIER",
      marker_kind: "FIRST_R4_UPGRADE",
      risk_tier: "R4",
      is_first_r4_or_r5: true,
      disclosure_date: "2023-05-08",
      date_basis: "PIT_DISCLOSURE",
      aligned_trade_date: "2023-05-10",
      period_end_date: "2023-03-31",
      close_adj_at_marker: 18_000,
      close_raw_at_marker: 21_500,
      calibrated_distress_prob: 0.09,
      risk_market_percentile: 88.5,
      relative_risk_lift: 2.8,
      drawdowns: null,
    },
  ],
  regulatory_markers: [
    {
      marker_type: "REGULATORY_EVENT",
      event_type: "WARNING",
      event_stage: "FIRST_ENTRY",
      event_date: "2024-08-15",
      effective_from: "2024-08-15",
      resolution_date: null,
      aligned_trade_date: "2024-08-15",
      close_adj_at_marker: 25_000,
      close_raw_at_marker: 25_000,
      raw_headline: "Cảnh báo thử nghiệm",
      source_provider: "HOSE",
      source_url: "https://example.invalid/hose",
      drawdowns: null,
    },
  ],
  earliest_warning_summary: null,
};

describe("Lightweight Charts v5 Price & Volume Overlay Engine", () => {
  it("sorts price series ascending, builds Volume histogram and dual PIT markers", () => {
    const light = buildLightweightPriceSeries(sampleOverlay, LIGHT_CHART_PALETTE, "light");
    expect(light.orderedPoints.map((p) => p.trade_date)).toEqual([
      "2023-05-10",
      "2024-08-15",
      "2026-11-20",
    ]);
    expect(light.areaData.map((d) => d.value)).toEqual([18_000, 25_000, 27_500]);
    expect(light.hasVolume).toBe(true);
    expect(light.volumeData).toHaveLength(3);
    expect(light.markers).toHaveLength(2);
    expect(light.markers[0].shape).toBe("arrowDown");
    expect(light.markers[0].position).toBe("aboveBar");
    expect(light.markers[1].shape).toBe("circle");
    expect(light.markers[1].position).toBe("belowBar");

    const dark = buildLightweightPriceSeries(sampleOverlay, DARK_CHART_PALETTE, "dark");
    expect(JSON.stringify(dark.markers)).not.toContain("#6B4C9A");
  });

  it("computes visible ranges for 1Y/3Y/5Y/ALL and normalizes Time formats", () => {
    const dates = ["2021-01-04", "2023-06-15", "2025-11-20", "2026-11-20"];
    expect(computeLightweightVisibleRange(dates, "ALL")).toBeNull();
    expect(computeLightweightVisibleRange(dates, "1Y")).toEqual({
      from: "2025-11-20",
      to: "2026-11-20",
    });
    expect(computeLightweightVisibleRange(dates, "3Y")).toEqual({
      from: "2025-11-20",
      to: "2026-11-20",
    });

    expect(normalizeLightweightTimeToIso("2026-11-20")).toBe("2026-11-20");
    expect(normalizeLightweightTimeToIso({ year: 2026, month: 5, day: 4 })).toBe("2026-05-04");
    expect(normalizeLightweightTimeToIso(undefined)).toBeNull();
    expect(formatCompactVolumeVi(18_400_000)).toBe("18,40 tr");
    expect(formatCompactVolumeVi(450_000)).toBe("450,0 N");
  });

  it("applies zero-lag confined tooltip defaults across ECharts charts", () => {
    const opt = applyChartThemeDefaults(
      { tooltip: { trigger: "axis", axisPointer: { type: "shadow" } } },
      "light",
      false,
    );
    const tip = opt.tooltip as Record<string, unknown>;
    expect(tip.confine).toBe(true);
    expect(tip.transitionDuration).toBe(0);
    expect((tip.axisPointer as Record<string, unknown>).animation).toBe(false);
  });
});
