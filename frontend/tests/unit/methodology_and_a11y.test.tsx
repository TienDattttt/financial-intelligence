// @vitest-environment jsdom
import * as React from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import MethodologyPage from "@/app/methodology/page";
import { WALK_FORWARD_METRIC_META } from "@/components/charts/ModelCardCharts";
import { MethodologyFormulaCards } from "@/components/financial/MethodologyFormulaCards";
import { MethodologyModelsTab } from "@/components/methodology/MethodologyModelsTab";
import { ManskiSurvivorshipCard } from "@/components/methodology/MethodologyV21Cards";
import { resolveFeatureDriftBadge } from "@/lib/compliance";
import { getMlFeatureLabel } from "@/lib/domain-labels";
import type { ModelCardResponse } from "@/types/api";

const mockReplace = vi.fn();
let mockTabParam: string | null = null;

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: vi.fn(),
    replace: mockReplace,
  }),
  useSearchParams: () => ({
    get: (key: string) => (key === "tab" ? mockTabParam : null),
  }),
}));

vi.mock("@/components/providers/app-providers", () => ({
  useAppState: () => ({
    snapshotId: "snap_test_001",
  }),
}));

vi.mock("@/hooks/use-finintel-queries", () => ({
  useMetaDictionary: () => ({
    isLoading: false,
    isError: false,
    data: {
      snapshot_id: "snap_test_001",
      ratios: [
        {
          ratio_name: "roe_total",
          display_name_vn: "ROE tổng hợp",
          category: "PROFITABILITY",
          format_type: "PERCENT",
          direction: "HIGHER_IS_BETTER",
          formula_display: "IS_NET_INCOME / BS_TOTAL_EQUITY",
          description_vn: "Tỷ suất sinh lời trên vốn chủ sở hữu.",
        },
      ],
      red_flags: Array.from({ length: 10 }, (_, idx) => {
        const num = String(idx + 1).padStart(2, "0");
        return {
          flag_code:
            idx === 9
              ? "RF_10_POST_AUDIT_PROFIT_DOWNGRADE"
              : `RF_${num}_SAMPLE_RULE`,
          title_vn:
            idx === 9
              ? "Sụt giảm trọng yếu lợi nhuận sau kiểm toán"
              : `Quy tắc kiểm tra ${num}`,
          default_severity: idx === 9 ? "HIGH" : "MEDIUM",
          methodology_ref: "VAS TT200/TT99",
          description_vn: "Điều kiện kích hoạt chuẩn Point-in-Time.",
        };
      }),
    },
  }),
  useModelCard: () => ({
    isLoading: false,
    isError: false,
    data: null,
  }),
  useSnapshotOverview: () => ({
    isLoading: false,
    isError: false,
    data: {
      snapshot_id: "snap_test_001",
      total_issuers: 685,
      total_ratio_periods: 18420,
      pass_periods: 17900,
      warning_periods: 520,
      quarantined_rows: 3,
    },
  }),
  useQualitySummary: () => ({
    isLoading: false,
    isError: false,
    data: {
      snapshot_id: "snap_test_001",
      total: 1,
      limit: 25,
      offset: 0,
      items: [
        {
          issuer_id: "ISS_FPT",
          period_end_date: "2026-09-30",
          period_type: "QUARTER",
          statement_scope: "CONSOLIDATED",
          quality_status: "PASS",
          warning_codes: [],
          info_codes: ["CROSS_PROVIDER_DISCREPANCY_WARN"],
          checked_at: "2026-10-25",
        },
      ],
    },
  }),
  useQualityQuarantine: () => ({
    isLoading: false,
    isError: false,
    data: {
      snapshot_id: "snap_test_001",
      total: 1,
      limit: 25,
      offset: 0,
      items: [
        {
          filing_id: "FIL_XYZ_2025_Q4",
          issuer_id: "ISS_XYZ",
          period_end_date: "2025-12-31",
          period_type: "QUARTER",
          rule_code: "BS_IDENTITY_MISMATCH",
          severity: "CRITICAL",
        },
      ],
    },
  }),
  useAllIssuers: () => ({
    data: [
      { issuer_id: "ISS_FPT", ticker: "FPT" },
      { issuer_id: "ISS_XYZ", ticker: "XYZ" },
    ],
  }),
}));

describe("TASK-12 (.tsx JSDOM): /methodology WAI-ARIA tabs, 10 red flags, and focusable scroll regions", () => {
  beforeEach(() => {
    mockReplace.mockReset();
    mockTabParam = null;
  });

  afterEach(() => {
    cleanup();
  });

  it("renders WAI-ARIA tablist + tabpanel, 10 red flags without RF_10 leaks, and focusable scroll regions", () => {
    const { container } = render(<MethodologyPage />);

    const tablist = screen.getByRole("tablist", {
      name: /Các mục tài liệu phương pháp/i,
    });
    expect(tablist).toBeTruthy();

    const tabs = screen.getAllByRole("tab");
    expect(tabs).toHaveLength(3);
    expect(tabs[0].getAttribute("aria-selected")).toBe("true");
    expect(tabs[0].getAttribute("tabindex")).toBe("0");
    expect(tabs[1].getAttribute("tabindex")).toBe("-1");
    expect(tabs[0].getAttribute("aria-controls")).toBe(
      "methodology-panel-dictionary",
    );

    const panel = screen.getByRole("tabpanel");
    expect(panel.id).toBe("methodology-panel-dictionary");

    expect(
      screen.getByText(/10 quy tắc phát hiện bất thường kế toán/i),
    ).toBeTruthy();
    expect(screen.getByText("Quy tắc 10")).toBeTruthy();
    expect(container.textContent).not.toContain("RF_10");

    const scrollWrappers = Array.from(
      container.querySelectorAll('div.overflow-x-auto:not([role="tablist"])'),
    );
    expect(scrollWrappers.length).toBeGreaterThanOrEqual(2);
    for (const wrapper of scrollWrappers) {
      expect(wrapper.getAttribute("tabindex")).toBe("0");
      expect(wrapper.getAttribute("role")).toBe("region");
      expect(wrapper.getAttribute("aria-label")).toBeTruthy();
    }

    tabs[0].focus();
    fireEvent.keyDown(tabs[0], { key: "ArrowRight" });
    expect(mockReplace).toHaveBeenCalledWith("/methodology?tab=models", {
      scroll: false,
    });
  });

  it("renders Quality tab scroll regions and CROSS_PROVIDER_DISCREPANCY_WARN in Vietnamese", () => {
    mockTabParam = "quality";
    const { container } = render(<MethodologyPage />);

    const panel = screen.getByRole("tabpanel");
    expect(panel.id).toBe("methodology-panel-quality");
    expect(
      screen.getByText(/Chênh lệch số liệu giữa hai nguồn cung cấp/i),
    ).toBeTruthy();
    expect(container.textContent).not.toContain("CROSS_PROVIDER_DISCREPANCY_WARN");

    const scrollWrappers = Array.from(
      container.querySelectorAll('div.overflow-x-auto:not([role="tablist"])'),
    );
    expect(scrollWrappers.length).toBeGreaterThanOrEqual(2);
    for (const wrapper of scrollWrappers) {
      expect(wrapper.getAttribute("tabindex")).toBe("0");
      expect(wrapper.getAttribute("role")).toBe("region");
    }
  });

  it("renders Merton Distance-to-Default institutional formula card without internal tokens", () => {
    const { container } = render(<MethodologyFormulaCards />);
    expect(
      screen.getByText(/Merton Distance-to-Default \(Bharath & Shumway 2008\)/i),
    ).toBeTruthy();
    expect(screen.getByText(/EDF = Φ\(−DTD\)/i)).toBeTruthy();
    expect(container.textContent).not.toContain("BS_SHORT_TERM_BORROWINGS");
  });
});

vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    ...rest
  }: {
    href: string;
    children: React.ReactNode;
    [key: string]: unknown;
  }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

vi.mock("echarts/core", () => ({
  use: vi.fn(),
  init: () => ({
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
    on: vi.fn(),
    off: vi.fn(),
    getDataURL: vi.fn(() => "data:image/png;base64,AA=="),
    getZr: () => ({ on: vi.fn(), off: vi.fn() }),
  }),
}));

vi.mock("@/lib/echarts-theme", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/echarts-theme")>();
  return {
    ...actual,
    useChartTheme: () => ({
      theme: "light" as const,
      palette: actual.LIGHT_CHART_PALETTE,
      reducedMotion: false,
    }),
  };
});

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === "undefined") {
    globalThis.ResizeObserver = class ResizeObserver {
      observe() {}
      unobserve() {}
      disconnect() {}
    };
  }
});

describe("T0.6: PR-AUC label must not conflate PR-AUC with accuracy", () => {
  it("WALK_FORWARD_METRIC_META.pr_auc.label names Precision–Recall and never 'chính xác'", () => {
    // PR-AUC ≠ accuracy: on a 3.73%-prevalence panel, accuracy is meaningless,
    // and the old label "PR-AUC (Độ chính xác nhóm hiếm)" misstates the metric.
    const label = WALK_FORWARD_METRIC_META.pr_auc.label;
    expect(label).toContain("Precision");
    expect(label).toContain("Recall");
    expect(label).not.toContain("chính xác");
  });
});

const FORBIDDEN_ND88_RE = new RegExp(
  [
    "xếp\\s+hạng\\s+tín" + "\\s+nhiệm",
    "(?:xếp\\s+)?bậc\\s+tín" + "\\s+nhiệm",
    "phân\\s+tầng\\s+tín" + "\\s+nhiệm",
    "\\btín" + "\\s+nhiệm\\b",
    "khuyến\\s+nghị\\s+(?:mua|bán)(?:\\s*/\\s*(?:mua|bán))?",
  ].join("|"),
  "i",
);

function makeModelCardQuery(
  data: ModelCardResponse | null,
): UseQueryResult<ModelCardResponse | null> {
  return {
    data,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  } as unknown as UseQueryResult<ModelCardResponse | null>;
}

function makeBaseModelCard(
  overrides?: Partial<ModelCardResponse>,
): ModelCardResponse {
  return {
    snapshot_id: "snap_v21_test",
    schema_version: 2,
    run_id: "run_v21_test",
    model_version: "xgboost-layer4b-v3",
    model_role: "CALIBRATED_PD_MODEL",
    target_mode: "REGULATORY_DISTRESS",
    statement_scope: "CONSOLIDATED",
    feature_set: "V2_PARSIMONIOUS_MULTIMODAL",
    feature_count: 28,
    selected_features: ["roa", "excess_return_12m", "overdue_or_late_count_4q"],
    peer_standardization_mode: "PIT_REGIME_SYMMETRIC",
    trained_as_of: "2025-12-31",
    generated_at: "2026-12-06T00:00:00Z",
    artifact_sha256: "abc123",
    platt_slope: 1.0,
    platt_intercept: 0.0,
    prior_shift_calibration: "prior_adjusted_recent8q",
    prior_shift_applied: true,
    prior_shift_target_prior: 0.0535,
    train_prevalence: 0.0373,
    risk_tier_cutoffs: {
      R2_min_pd: 0.0407,
      R3_min_pd: 0.0781,
      R4_min_pd: 0.1449,
      R5_min_pd: 0.2202,
    },
    f2_thresholds: { XGBoost: 0.12 },
    walk_forward: {
      test_years: [2022, 2023, 2024, 2025],
      skipped_years: [2021],
      skipped_year_reasons: { "2021": "EXACT_FILING coverage below threshold" },
      pooled_reference_train_prevalence: 0.0373,
      per_year: [
        {
          year: 2022,
          train_rows: 3000,
          train_positive_rows: 110,
          train_unique_positive_issuers: 35,
          test_rows: 2200,
          test_positive_rows: 120,
          test_unique_positive_issuers: 42,
          unseen_rows: 200,
          unseen_positive_rows: 10,
          unseen_unique_positive_issuers: 4,
          models: {
            Baseline_2_Logit: { roc_auc: 0.78, pr_auc: 0.21, brier_skill_score: 0.11, recall_at_top_10_percent: 0.5 },
            XGBoost: { roc_auc: 0.83, pr_auc: 0.26, brier_skill_score: 0.18, recall_at_top_10_percent: 0.62 },
          },
          true_unseen_models: {
            Baseline_2_Logit: { roc_auc: 0.76, pr_auc: 0.19, brier_skill_score: 0.09, recall_at_top_10_percent: 0.45 },
            XGBoost: { roc_auc: 0.81, pr_auc: 0.24, brier_skill_score: 0.16, recall_at_top_10_percent: 0.58 },
          },
        },
      ],
      summary_all_oos: [
        {
          model: "Baseline_2_Logit",
          yearly_roc_auc_mean: 0.78,
          yearly_pr_auc_mean: 0.21,
          pooled_point: { roc_auc: 0.78, pr_auc: 0.21, brier_skill_score: 0.11, recall_at_top_10_percent: 0.5 },
          pooled_ci95: { roc_auc: [0.74, 0.82], pr_auc: [0.16, 0.26] },
          n_bootstrap_valid: 1000,
          n_clusters: 685,
        },
        {
          model: "XGBoost",
          yearly_roc_auc_mean: 0.83,
          yearly_pr_auc_mean: 0.26,
          pooled_point: { roc_auc: 0.83, pr_auc: 0.26, brier_skill_score: 0.18, recall_at_top_10_percent: 0.62 },
          pooled_ci95: { roc_auc: [0.8, 0.86], pr_auc: [0.21, 0.31] },
          n_bootstrap_valid: 1000,
          n_clusters: 685,
        },
      ],
      summary_true_unseen: [],
      stratified_oos_comparisons: {
        XGBoost_vs_Logit: {
          equal_year_macro: {
            delta_point: { pr_auc: 0.0388, prg_auc: 0.112, roc_auc: 0.045, brier_score: -0.004 },
            delta_ci95: {
              pr_auc: [0.011, 0.067],
              prg_auc: [0.045, 0.181],
              roc_auc: [0.025, 0.066],
              brier_score: [-0.007, -0.001],
            },
            p_value_two_sided: { pr_auc: 0.008, prg_auc: 0.002, roc_auc: 0.0, brier_score: 0.004 },
          },
          positive_weighted: {
            delta_point: { pr_auc: 0.0425, prg_auc: 0.121, roc_auc: 0.048, brier_score: -0.005 },
            delta_ci95: {
              pr_auc: [0.014, 0.071],
              prg_auc: [0.052, 0.19],
              roc_auc: [0.028, 0.069],
              brier_score: [-0.008, -0.002],
            },
            p_value_two_sided: { pr_auc: 0.004, prg_auc: 0.001, roc_auc: 0.0, brier_score: 0.002 },
          },
          per_year_deltas: { "2022": { pr_auc: 0.0513 } },
          per_year_win_count: {
            pr_auc: [4, 4],
            prg_auc: [4, 4],
            roc_auc: [4, 4],
            brier_score: [4, 4],
          },
          evaluated_years: [2022, 2023, 2024, 2025],
          n_bootstrap_valid: 1000,
          n_clusters: 685,
        },
      },
    },
    risk_tier_reliability: {
      evaluation_source: "WALK_FORWARD_POOLED_OOS",
      cutoffs: { R2_min_pd: 0.0407, R3_min_pd: 0.0781, R4_min_pd: 0.1449, R5_min_pd: 0.2202 },
      tiers: [
        { risk_tier: "R1", count: 5000, share: 0.55, positive_count: 50, empirical_event_rate: 0.01, mean_predicted_pd: 0.012 },
        { risk_tier: "R5", count: 400, share: 0.044, positive_count: 140, empirical_event_rate: 0.35, mean_predicted_pd: 0.31 },
      ],
      is_monotone_non_decreasing: true,
    },
    taxonomy_drift_psi: {
      reference_taxonomy: "VAS_TT200_2014",
      target_taxonomy: "VAS_TT99_2025",
      reference_rows: 4580,
      target_rows: 1656,
      mean_feature_psi: 0.042,
      max_feature_psi: 0.268,
      features_psi_gt_0_25: ["excess_return_12m"],
      mean_ref_missing_rate: 0.01,
      mean_tgt_missing_rate: 0.012,
      score_drift: {
        score_psi: 0.0188,
        ref_mean_pd: 0.048,
        tgt_mean_pd: 0.049,
        ref_r4_r5_share: 0.11,
        tgt_r4_r5_share: 0.114,
        r4_r5_share_delta: 0.004,
      },
      shap_weighted_psi: 0.0224,
      gain_weighted_psi: 0.0195,
      active_feature_max_psi: 0.0326,
      active_missing_psi_features: [],
      feature_drift: [
        {
          feature: "excess_return_12m",
          psi: 0.268,
          ref_missing_rate: 0.01,
          tgt_missing_rate: 0.015,
          missing_rate_delta: 0.005,
          domain: "MARKET",
        },
        {
          feature: "roa",
          psi: 0.0324,
          ref_missing_rate: 0.0,
          tgt_missing_rate: 0.0,
          missing_rate_delta: 0.0,
          domain: "VAS_ACCOUNTING",
        },
        {
          feature: "overdue_or_late_count_4q",
          psi: 0.041,
          ref_missing_rate: 0.0,
          tgt_missing_rate: 0.01,
          missing_rate_delta: 0.01,
          domain: "DISCLOSURE",
        },
      ],
    },
    tt99_mrm_gate: {
      verdict: "READY_FOR_GA",
      shadow_mode_active: false,
      auto_promote_allowed: true,
      tt99_sample_count: 1656,
      min_shadow_samples: 30,
      min_ga_samples: 150,
      psi_breach_threshold: 0.25,
      missing_jump_threshold: 0.15,
      max_feature_psi: 0.268,
      max_missing_jump: 0.0194,
      breached_psi_features: [],
      breached_missing_features: [],
      non_finite_features: [],
      summary_vi:
        "Đạt chuẩn kiểm định MRM TT99/2025 (1656 mẫu): chỉ tiêu kế toán TT99 và đầu ra mô hình ổn định dưới ngưỡng PSI < 0.25, đủ điều kiện vận hành chính thức.",
      gate_scope: "ACCOUNTING_AND_MODEL_OUTPUT",
      accounting_max_psi: 0.0326,
      accounting_max_missing_jump: 0.01,
      score_psi: 0.0188,
      shap_weighted_psi: 0.0224,
      gain_weighted_psi: 0.0195,
      market_regime_advisory: true,
      market_advisory_features: ["excess_return_12m"],
      active_missing_psi_features: [],
    },
    case_studies: [],
    limitations: [
      "Phạm vi áp dụng: chỉ chấm điểm doanh nghiệp phi tài chính niêm yết (CORPORATE).",
    ],
    survivorship_sensitivity: {
      full_window_start_year: 2018,
      full_window_end_year: 2025,
      full_window_total_forced: 154,
      full_window_covered: 93,
      full_window_missing: 61,
      full_window_omission_rate: 61 / 154,
      corporate_only_forced_total: 153,
      corporate_only_missing_count: 60,
      corporate_only_omission_rate: 60 / 153,
      evaluated_years: [2022, 2023, 2024, 2025],
      window_total_forced: 69,
      window_covered: 44,
      window_missing_total: 25,
      window_missing_corporate_count: 25,
      observed_rows: 9176,
      observed_positives: 491,
      observed_base_rate: 0.0535,
      scenarios: {
        low: {
          avg_positive_quarters: 2.5,
          avg_total_quarters: 6.0,
          adjusted_base_rate: 0.0613,
          moc_odds_multiplier: 1.155,
        },
        mid: {
          avg_positive_quarters: 3.5,
          avg_total_quarters: 8.0,
          adjusted_base_rate: 0.0636,
          moc_odds_multiplier: 1.201,
        },
        high: {
          avg_positive_quarters: 4.0,
          avg_total_quarters: 10.0,
          adjusted_base_rate: 0.0658,
          moc_odds_multiplier: 1.246,
        },
      },
      external_forced_in_catalog_absent_from_v3_tickers: ["CTX", "DNM", "KSQ", "PXS"],
      v3_onset_verified_tickers: ["CTX", "DNM", "KSQ", "PXS"],
      v3_onset_verified_count: 4,
    },
    ...overrides,
  };
}

describe("Task 7 V2.1 MethodologyModelsTab: MRM Advisory, Manski Survivorship, Stratified Bootstrap & Legacy Compatibility", () => {
  afterEach(() => {
    cleanup();
  });

  it("renders V2.1 MRM KPI tiles, amber MARKET_REGIME_ADVISORY callout, dynamic aria-label, Manski bounds, and Stratified Bootstrap", () => {
    const card = makeBaseModelCard();
    const { container } = render(
      <MethodologyModelsTab
        modelCardQuery={makeModelCardQuery(card)}
        scrollRegionClassName="overflow-x-auto"
      />,
    );

    expect(screen.getByText("PSI Kế toán TT99 tối đa")).toBeTruthy();
    expect(screen.getByText("0,033")).toBeTruthy();
    expect(screen.getByText(/PSI điểm số \(BBSD\)/i)).toBeTruthy();
    expect(screen.getByText("0,019")).toBeTruthy();
    expect(screen.getByText("SHAP-weighted PSI")).toBeTruthy();
    expect(screen.getByText("0,022")).toBeTruthy();

    const advisoryCallout = screen.getByRole("status");
    const excessLabel = getMlFeatureLabel("excess_return_12m");
    expect(excessLabel).not.toBe("Chỉ tiêu định lượng mô hình");
    expect(advisoryCallout.textContent).toContain(excessLabel);

    const driftRegion = screen.getByRole("region", {
      name: "Bảng độ ổn định PSI 3 biến đầu vào",
    });
    expect(driftRegion).toBeTruthy();
    expect(
      screen.queryByRole("region", { name: "Bảng độ ổn định PSI 23 biến đầu vào" }),
    ).toBeNull();

    const excessRow = within(driftRegion).getByText(excessLabel).closest("tr");
    expect(excessRow).toBeTruthy();
    expect(within(excessRow!).getByText("Thị trường")).toBeTruthy();
    expect(within(excessRow!).getByText("Cảnh báo thị trường (Advisory)")).toBeTruthy();
    expect(within(excessRow!).queryByText("Dịch chuyển cao")).toBeNull();

    const roaRow = within(driftRegion)
      .getByText(getMlFeatureLabel("roa"))
      .closest("tr");
    expect(roaRow).toBeTruthy();
    expect(within(roaRow!).getByText("Kế toán VAS")).toBeTruthy();
    expect(within(roaRow!).getByText("Ổn định")).toBeTruthy();

    const disclosureRow = within(driftRegion)
      .getByText(getMlFeatureLabel("overdue_or_late_count_4q"))
      .closest("tr");
    expect(disclosureRow).toBeTruthy();
    expect(within(disclosureRow!).getByText("Công bố")).toBeTruthy();

    expect(container.textContent).toContain("61/154");
    expect(container.textContent).toContain("6,13%");
    expect(container.textContent).toContain("6,58%");
    expect(container.textContent).toContain("1,16×");
    expect(container.textContent).toContain("1,25×");
    expect(container.textContent).toContain("4/4");

    expect(container.textContent).toContain("ΔPR-AUC");
    expect(container.textContent).toContain("ΔPRG-AUC");
    expect(container.textContent).toContain("Trung bình đều từng năm");
    expect(container.textContent).toContain("Trọng số theo số sự cố");
    expect(container.textContent).not.toMatch(FORBIDDEN_ND88_RE);
  });

  it("renders red 'Dịch chuyển cao' breach badge on DRIFT_BREACH accounting feature", () => {
    const base = makeBaseModelCard();
    const card = makeBaseModelCard({
      taxonomy_drift_psi: {
        ...base.taxonomy_drift_psi,
        max_feature_psi: 0.3,
        features_psi_gt_0_25: ["roa"],
        feature_drift: [
          {
            feature: "roa",
            psi: 0.3,
            ref_missing_rate: 0.0,
            tgt_missing_rate: 0.01,
            missing_rate_delta: 0.01,
            domain: "VAS_ACCOUNTING",
          },
        ],
      },
      tt99_mrm_gate: {
        ...base.tt99_mrm_gate!,
        verdict: "DRIFT_BREACH",
        shadow_mode_active: true,
        auto_promote_allowed: false,
        accounting_max_psi: 0.3,
        breached_psi_features: ["roa"],
        market_regime_advisory: false,
        market_advisory_features: [],
      },
    });

    render(
      <MethodologyModelsTab
        modelCardQuery={makeModelCardQuery(card)}
        scrollRegionClassName="overflow-x-auto"
      />,
    );

    const driftRegion = screen.getByRole("region", {
      name: "Bảng độ ổn định PSI 1 biến đầu vào",
    });
    expect(within(driftRegion).getByText("Dịch chuyển cao")).toBeTruthy();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("renders legacy V3 ModelCardResponse with null/undefined V2.1 fields cleanly without throwing", () => {
    const base = makeBaseModelCard();
    const legacyCard = {
      ...base,
      survivorship_sensitivity: null,
      walk_forward: {
        ...base.walk_forward,
        stratified_oos_comparisons: null,
        tier_occupancy_audit: null,
      },
      taxonomy_drift_psi: {
        reference_taxonomy: "VAS_TT200_2014",
        target_taxonomy: "VAS_TT99_2025",
        reference_rows: 4000,
        target_rows: 1200,
        mean_feature_psi: 0.05,
        max_feature_psi: 0.25,
        features_psi_gt_0_25: ["roa"],
        mean_ref_missing_rate: 0.01,
        mean_tgt_missing_rate: 0.01,
        score_drift: null,
        feature_drift: [
          {
            feature: "roa",
            psi: 0.25,
            ref_missing_rate: 0.01,
            tgt_missing_rate: 0.02,
            missing_rate_delta: 0.01,
          },
          {
            feature: "current_ratio",
            psi: 0.04,
            ref_missing_rate: 0.0,
            tgt_missing_rate: 0.0,
            missing_rate_delta: 0.0,
          },
        ],
      },
      tt99_mrm_gate: {
        verdict: "DRIFT_BREACH",
        shadow_mode_active: true,
        auto_promote_allowed: false,
        tt99_sample_count: 1200,
        min_shadow_samples: 30,
        min_ga_samples: 150,
        psi_breach_threshold: 0.25,
        missing_jump_threshold: 0.15,
        max_feature_psi: 0.25,
        max_missing_jump: 0.01,
        breached_psi_features: ["roa"],
        breached_missing_features: [],
        non_finite_features: [],
        summary_vi: "Vượt ngưỡng PSI kế toán >= 0,25.",
      },
    } as unknown as ModelCardResponse;

    const { container } = render(
      <MethodologyModelsTab
        modelCardQuery={makeModelCardQuery(legacyCard)}
        scrollRegionClassName="overflow-x-auto"
      />,
    );

    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByText(/Manski/i)).toBeNull();
    expect(screen.queryByText(/Bootstrap phân tầng/i)).toBeNull();

    const driftRegion = screen.getByRole("region", {
      name: "Bảng độ ổn định PSI 2 biến đầu vào",
    });
    expect(within(driftRegion).getByText("Dịch chuyển cao")).toBeTruthy();
    expect(within(driftRegion).getByText("Ổn định")).toBeTruthy();
    expect(within(driftRegion).getAllByText("—").length).toBeGreaterThanOrEqual(2);
    expect(container.textContent).toContain("SHAP-weighted PSI");
  });

  it("hides 'Không chặn GA' advisory callout on DRIFT_BREACH even if persisted market_regime_advisory is true", () => {
    const base = makeBaseModelCard();
    const card = makeBaseModelCard({
      taxonomy_drift_psi: {
        ...base.taxonomy_drift_psi,
        feature_drift: [
          {
            feature: "excess_return_12m",
            psi: 0.3,
            ref_missing_rate: 0.01,
            tgt_missing_rate: 0.01,
            missing_rate_delta: 0.0,
            domain: "MARKET",
          },
          {
            feature: "roa",
            psi: 0.35,
            ref_missing_rate: 0.0,
            tgt_missing_rate: 0.0,
            missing_rate_delta: 0.0,
            domain: "VAS_ACCOUNTING",
          },
        ],
      },
      tt99_mrm_gate: {
        ...base.tt99_mrm_gate!,
        verdict: "DRIFT_BREACH",
        shadow_mode_active: true,
        auto_promote_allowed: false,
        market_regime_advisory: true,
        market_advisory_features: ["excess_return_12m"],
        breached_psi_features: ["roa"],
      },
    });

    const { container } = render(
      <MethodologyModelsTab
        modelCardQuery={makeModelCardQuery(card)}
        scrollRegionClassName="overflow-x-auto"
      />,
    );

    expect(screen.queryByRole("status")).toBeNull();
    expect(container.textContent).not.toContain("Không chặn GA");

    const driftRegion = screen.getByRole("region", {
      name: "Bảng độ ổn định PSI 2 biến đầu vào",
    });
    const excessRow = within(driftRegion)
      .getByText(getMlFeatureLabel("excess_return_12m"))
      .closest("tr");
    expect(excessRow).toBeTruthy();
    expect(within(excessRow!).getByText("Dịch chuyển cao")).toBeTruthy();
    expect(within(excessRow!).queryByText("Cảnh báo thị trường (Advisory)")).toBeNull();
  });

  it("resolveFeatureDriftBadge returns amber advisory on SHADOW_MONITORING for MARKET/DISCLOSURE >= 0.25 and red on non-advisory verdicts", () => {
    expect(resolveFeatureDriftBadge(0.3, "MARKET", "SHADOW_MONITORING")).toEqual({
      tone: "mid",
      label: "Cảnh báo thị trường (Advisory)",
    });
    expect(resolveFeatureDriftBadge(0.25, "DISCLOSURE", "SHADOW_MONITORING")).toEqual({
      tone: "mid",
      label: "Cảnh báo thị trường (Advisory)",
    });
    expect(resolveFeatureDriftBadge(0.3, "VAS_ACCOUNTING", "SHADOW_MONITORING")).toEqual({
      tone: "high",
      label: "Dịch chuyển cao",
    });
    expect(resolveFeatureDriftBadge(0.3, "MARKET", "INSUFFICIENT_TT99_SAMPLES")).toEqual({
      tone: "high",
      label: "Dịch chuyển cao",
    });
    expect(resolveFeatureDriftBadge(0.3, "MARKET", "DRIFT_BREACH")).toEqual({
      tone: "high",
      label: "Dịch chuyển cao",
    });
    expect(resolveFeatureDriftBadge(0.3, "MARKET", undefined)).toEqual({
      tone: "high",
      label: "Dịch chuyển cao",
    });
  });

  it("ManskiSurvivorshipCard uses lg:grid-cols-3 when v3_onset_verified_count is null and lg:grid-cols-4 when present", () => {
    const base = makeBaseModelCard();
    const { container: nullContainer } = render(
      <ManskiSurvivorshipCard
        sensitivity={{
          ...base.survivorship_sensitivity!,
          v3_onset_verified_count: null,
        }}
      />,
    );

    const threeColGrid = nullContainer.querySelector(".lg\\:grid-cols-3");
    expect(threeColGrid).toBeTruthy();
    expect(nullContainer.querySelector(".lg\\:grid-cols-4")).toBeNull();
    expect(threeColGrid!.children).toHaveLength(3);
    expect(nullContainer.textContent).not.toContain("Đối chiếu khởi phát sổ V3");

    cleanup();

    const { container: fourColContainer } = render(
      <ManskiSurvivorshipCard sensitivity={base.survivorship_sensitivity!} />,
    );
    const fourColGrid = fourColContainer.querySelector(".lg\\:grid-cols-4");
    expect(fourColGrid).toBeTruthy();
    expect(fourColContainer.querySelector(".lg\\:grid-cols-3")).toBeNull();
    expect(fourColGrid!.children).toHaveLength(4);
  });
});
