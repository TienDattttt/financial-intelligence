import type { SessionContextValue, SessionStatus, UserProfileResponse } from "@/auth/session-provider";
import type { components } from "@/types/api.generated";

export type CompanyProfileResponse = components["schemas"]["CompanyProfileResponse"];
export type CompanyStatementsResponse = components["schemas"]["CompanyStatementsResponse"];
export type CompanyFilingsResponse = components["schemas"]["CompanyFilingsResponse"];
export type CompanyBenchmarksSummaryResponse =
  components["schemas"]["CompanyBenchmarksSummaryResponse"];
export type RatioLineageResponse = components["schemas"]["RatioLineageResponse"];
export type CompanyBondSignalsResponse = components["schemas"]["CompanyBondSignalsResponse"];
export type CompanyMarketOverlayResponse = components["schemas"]["CompanyMarketOverlayResponse"];
export type SuggestedPeersResponse = components["schemas"]["SuggestedPeersResponse"];
export type AnomalyDriversResponse = components["schemas"]["AnomalyDriversResponse"];

export const SAMPLE_USER: UserProfileResponse = {
  user_id: "user-123",
  email: "analyst@finintel.vn",
  display_name: "Minh Anh",
  role: "RESEARCHER",
  consents: [],
  active_sessions_count: 1,
  created_at: "2026-01-01T00:00:00Z",
  email_verified: true,
};

export const SAMPLE_DGC_PROFILE: CompanyProfileResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  issuer_id: "issuer-dgc",
  company_name_vn: "CTCP Tập đoàn Hóa chất Đức Giang",
  accounting_regime: "CORPORATE",
  statement_scope: "CONSOLIDATED",
  period_view: "TTM",
  latest_taxonomy_version: "VAS_TT200_2014",
  latest_quality_status: "PASS",
  latest_warning_codes: [],
  growth_series: [
    {
      period_end_date: "2026-03-31",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      taxonomy_version: "VAS_TT200_2014",
      IS_NET_REVENUE: 2_850_000_000_000,
      IS_NET_INCOME: 740_000_000_000,
      CF_OPERATING_CASH_FLOW: 690_000_000_000,
      revenue_growth_qoq: 0.084,
      revenue_growth_qoq_flag: "VALID",
      net_income_growth_qoq: 0.062,
      net_income_growth_qoq_flag: "VALID",
    },
  ],
  capital_structure_series: [],
  dupont_series: [],
  core_earnings_series: [
    {
      period_end_date: "2026-03-31",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      taxonomy_version: "VAS_TT200_2014",
      core_operating_profit_ttm: 3_100_000_000_000,
      core_operating_profit_flag: "VALID",
      core_operating_margin: 0.285,
      core_operating_margin_flag: "VALID",
      non_core_distortion_to_assets: 0.012,
      non_core_distortion_to_assets_flag: "VALID",
      core_to_ebt_ratio: 0.91,
      core_to_ebt_ratio_flag: "VALID",
    },
  ],
  red_flags: [
    {
      period_end_date: "2026-03-31",
      flag_code: "RF_02_AR_VS_REVENUE_DIVERGENCE",
      severity: "MEDIUM",
      flag_title_vn: "Khoản phải thu tăng nhanh hơn doanh thu",
      explanation_text_vn:
        "Phải thu khách hàng ngắn hạn tăng nhanh hơn tốc độ tăng doanh thu thuần 4 quý.",
      evidence_json: JSON.stringify({
        dso: 46,
        dso_prior: 34,
        revenue_growth_yoy: 0.084,
      }),
      filing_id: "FILING-DGC-2026Q1",
    },
  ],
  ratios_table: [
    {
      period_end_date: "2026-03-31",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      roe_total: 0.246,
      roe_total_flag: "VALID",
      roa: 0.184,
      gross_margin: 0.362,
      current_ratio: 3.15,
    },
  ],
  ml_scores: [
    {
      issuer_id: "issuer-dgc",
      statement_scope: "CONSOLIDATED",
      period_type: "QUARTER",
      period_end_date: "2026-03-31",
      filing_id: "FILING-DGC-2026Q1",
      model_role: "CALIBRATED_PD_MODEL",
      altman_z_double_prime: 5.42,
      altman_em_score: 7.1,
      altman_zone: "SAFE_ZONE",
      piotroski_f_score: 7,
      piotroski_valid_components_count: 9,
      piotroski_missing_criteria: [],
      piotroski_na_reason: null,
      beneish_m8_score: -2.41,
      beneish_flag: "VALID",
      anomaly_percentile_rank: 18.5,
      statistical_outlier_flag: false,
      distress_risk_score: 0.021,
      calibrated_distress_prob: 0.018,
      risk_tier: "R1",
      risk_market_percentile: 12.0,
      market_base_rate: 0.082,
      relative_risk_lift: 0.22,
      model_version: "xgb_mono_platt_v2.4",
      shap_top_drivers: {
        base_value: 0.082,
        prediction_score: 0.018,
        other_features_delta: -0.016,
        top_risk_increasing: [
          { feature: "dso", display_name_vn: "Số ngày thu tiền (DSO)", shap_delta: 0.014 },
        ],
        top_risk_decreasing: [
          { feature: "current_ratio", display_name_vn: "Thanh toán hiện hành", shap_delta: -0.062 },
        ],
      },
    },
  ],
};

export const SAMPLE_VCB_PROFILE: CompanyProfileResponse = {
  ...SAMPLE_DGC_PROFILE,
  ticker: "VCB",
  issuer_id: "issuer-vcb",
  company_name_vn: "Ngân hàng TMCP Ngoại thương Việt Nam",
  accounting_regime: "BANK",
  latest_taxonomy_version: "VAS_TT99_2025",
  latest_quality_status: "MIXED_TAXONOMY",
  growth_series: [
    {
      period_end_date: "2024-12-31",
      fiscal_year: 2024,
      taxonomy_version: "VAS_TT200_2014",
    },
    {
      period_end_date: "2026-03-31",
      fiscal_year: 2026,
      taxonomy_version: "VAS_TT99_2025",
    },
  ],
  ml_scores: [],
  red_flags: [],
  ratios_table: [],
};

export const SAMPLE_DGC_FILINGS: CompanyFilingsResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  issuer_id: "issuer-dgc",
  items: [
    {
      filing_id: "FILING-DGC-2026Q1",
      statement_type: "INCOME_STATEMENT",
      statement_scope: "CONSOLIDATED",
      period_type: "QUARTER",
      period_end_date: "2026-03-31",
      taxonomy_version: "VAS_TT200_2014",
      published_at: "2026-04-20",
      published_at_basis: "EXACT_FILING",
      effective_available_at: "2026-04-20",
      audit_status: "AUDITED",
      audit_opinion: "UNQUALIFIED",
      revision_no: 1,
      revision_reason: null,
      has_restatement: false,
      source_provider: "hose_pdf_extract",
    },
  ],
};

export const SAMPLE_DGC_LINEAGE_ROE: RatioLineageResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  issuer_id: "issuer-dgc",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  fiscal_year: 2026,
  fiscal_quarter: 1,
  period_end_date: "2026-03-31",
  ratio_name: "roe_total",
  display_name_vn: "ROE Tổng (Vốn chủ sở hữu bình quân)",
  formula: "IS_NET_INCOME / Avg(BS_TOTAL_EQUITY_t, BS_TOTAL_EQUITY_{t-4})",
  ratio_value: 0.246,
  status_flag: "VALID",
  taxonomy_version: "VAS_TT200_2014",
  denominator_mode: "AVERAGE_STOCK",
  anchor_filing_id: "FILING-DGC-2026Q1",
  source_filing_ids: ["FILING-DGC-2026Q1", "FILING-DGC-2025Q1"],
  numerator_components: [
    {
      role: "NUMERATOR",
      metric_id: "IS_NET_INCOME",
      period_type: "QUARTER",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      period_end_date: "2026-03-31",
      value: 3_150_000_000_000,
      filing_id: "FILING-DGC-2026Q1",
      taxonomy_version: "VAS_TT200_2014",
      derivation_method: "REPORTED_DIRECTLY",
      source_provider: "hose_pdf_extract",
      connector_name: "hose",
      published_at: "2026-04-20",
      published_at_basis: "EXACT_FILING",
      effective_available_at: "2026-04-20",
      canonical_content_sha256:
        "a1b2c3d4e5f678901234567890abcdef1234567890abcdef1234567890abcdef",
    },
  ],
  denominator_components: [
    {
      role: "DENOMINATOR",
      metric_id: "BS_TOTAL_EQUITY",
      period_type: "QUARTER",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      period_end_date: "2026-03-31",
      value: 12_800_000_000_000,
      filing_id: "FILING-DGC-2026Q1",
      taxonomy_version: "VAS_TT200_2014",
      derivation_method: "REPORTED_DIRECTLY",
      source_provider: "hose_pdf_extract",
      connector_name: "hose",
      published_at: "2026-04-20",
      published_at_basis: "EXACT_FILING",
      effective_available_at: "2026-04-20",
      canonical_content_sha256:
        "ff00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff",
    },
  ],
  orphan_filing_ids: [],
};

export const SAMPLE_DGC_STATEMENTS: CompanyStatementsResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  issuer_id: "issuer-dgc",
  statement_type: "INCOME_STATEMENT",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  periods: [
    {
      period_end_date: "2026-03-31",
      fiscal_year: 2026,
      fiscal_quarter: 1,
      label: "Q1/2026",
      taxonomy_version: "VAS_TT200_2014",
      audit_status: "AUDITED",
    },
    {
      period_end_date: "2024-06-30",
      fiscal_year: 2024,
      fiscal_quarter: 2,
      label: "Q2/2024",
      taxonomy_version: "VAS_TT200_2014",
      audit_status: "REVIEWED",
    },
  ],
  rows: [
    {
      metric_id: "IS_NET_REVENUE",
      display_name_vn: "Doanh thu thuần",
      tt200_code: "10",
      tt99_code: "10",
      unit: "VND",
      is_total: false,
      comparable_across_taxonomy: true,
      sort_order: 1,
      values: {
        "2026-03-31": 2_850_000_000_000,
        "2024-06-30": 1_100_000_000_000,
      },
      qoq_values: { "2026-03-31": 0.084, "2024-06-30": 0.02 },
      qoq_flags: { "2026-03-31": "VALID", "2024-06-30": "VALID" },
    },
    {
      metric_id: "IS_EPS_BASIC_REPORTED",
      display_name_vn: "Lãi cơ bản trên cổ phiếu",
      tt200_code: "70",
      tt99_code: "70",
      unit: "VND_PER_SHARE",
      is_total: false,
      comparable_across_taxonomy: true,
      sort_order: 2,
      values: {
        "2026-03-31": 4_250,
        "2024-06-30": 1_500,
      },
      qoq_values: { "2026-03-31": 0.05, "2024-06-30": 0.01 },
      qoq_flags: { "2026-03-31": "VALID", "2024-06-30": "VALID" },
    },
  ],
};

export const SAMPLE_DGC_SUMMARY: CompanyBenchmarksSummaryResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  issuer_id: "issuer-dgc",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  period_end_date: "2026-03-31",
  items: [
    {
      metric_name: "roe_total",
      display_name_vn: "ROE Tổng",
      category: "PROFITABILITY",
      unit: "%",
      format_type: "PERCENT",
      direction: "HIGHER_IS_BETTER",
      company_value: 0.246,
      peer_median: 0.142,
      peer_p25: 0.08,
      peer_p75: 0.21,
      percentile_rank: 88,
      peer_count: 18,
    },
  ],
};

export const SAMPLE_DGC_BOND: CompanyBondSignalsResponse = {
  snapshot_id: "snap-2026-q1",
  issuer_id: "issuer-dgc",
  ticker: "DGC",
  has_bond_data: true,
  has_outstanding_bonds: false,
  as_of_date: "2026-03-31",
  outstanding_bond_vnd: 0,
  bond_maturity_12m_vnd: 0,
  total_cash_and_st_investments_vnd: 9_500_000_000_000,
  cash_period_end_date: "2026-03-31",
  bond_maturity_to_cash_ratio: 0,
  bond_payment_delay_flag: false,
  liquidity_pressure_status: "NO_BONDS",
  source_provider: "hnx_cbonds",
  source_url: null,
  payload_sha256: "b0nd1234567890abcdef1234567890abcdef",
};

export const SAMPLE_DGC_OVERLAY: CompanyMarketOverlayResponse = {
  snapshot_id: "snap-2026-q1",
  issuer_id: "issuer-dgc",
  ticker: "DGC",
  as_of: "2026-03-31",
  latest_valuation: null,
  price_series: [],
  model_markers: [],
  regulatory_markers: [],
  earliest_warning_summary: null,
};

export const SAMPLE_DGC_PEERS: SuggestedPeersResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  period_end_date: "2026-03-31",
  peer_basis: "ICB_LEVEL_2",
  peers: [],
};

export const SAMPLE_DGC_ANOMALIES: AnomalyDriversResponse = {
  snapshot_id: "snap-2026-q1",
  ticker: "DGC",
  statement_scope: "CONSOLIDATED",
  period_type: "QUARTER",
  period_end_date: "2026-03-31",
  anomaly_percentile_rank: 18.5,
  statistical_outlier_flag: false,
  is_multivariate_outlier: false,
  drivers: [],
};

export function makeJsonResponse(status: number, body: unknown): Response {
  return new Response(body === null ? "null" : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export interface DgcFetchMockOptions {
  profileOverride?: Partial<CompanyProfileResponse>;
  lineageOverride?: Partial<RatioLineageResponse>;
  handoffMode?: number | "reject" | ((attempt: number) => number | "reject");
  onRequest?: (url: string, init?: RequestInit) => void;
}

export function createDgcFetchMock(opts?: DgcFetchMockOptions) {
  const requestedUrls: string[] = [];
  const lineageCalls: string[] = [];
  const handoffCalls: Array<{ body: Record<string, unknown>; headers: Headers }> = [];

  const fetchMock = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    requestedUrls.push(url);
    opts?.onRequest?.(url, init);

    if (url.includes("/api/v3/workspace/handoff") && method === "PUT") {
      const headers = new Headers(init?.headers);
      const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
      handoffCalls.push({ body, headers });
      const attempt = handoffCalls.length;
      const mode =
        typeof opts?.handoffMode === "function"
          ? opts.handoffMode(attempt)
          : (opts?.handoffMode ?? 200);
      if (mode === "reject") {
        throw new Error("Network failure during workspace handoff");
      }
      return makeJsonResponse(
        mode,
        mode >= 400
          ? { detail: "Handoff temporarily failed" }
          : { ...body, updated_at: "2026-04-20T10:00:00Z" },
      );
    }
    if (url.includes("/api/v1/companies/DGC/profile")) {
      return makeJsonResponse(200, { ...SAMPLE_DGC_PROFILE, ...opts?.profileOverride });
    }
    if (url.includes("/api/v2/companies/DGC/filings")) {
      return makeJsonResponse(200, SAMPLE_DGC_FILINGS);
    }
    if (url.includes("/api/v1/companies/DGC/lineage")) {
      lineageCalls.push(url);
      return makeJsonResponse(200, { ...SAMPLE_DGC_LINEAGE_ROE, ...opts?.lineageOverride });
    }
    if (url.includes("/api/v2/companies/DGC/statements")) {
      return makeJsonResponse(200, SAMPLE_DGC_STATEMENTS);
    }
    if (url.includes("/api/v2/companies/DGC/benchmarks/summary")) {
      return makeJsonResponse(200, SAMPLE_DGC_SUMMARY);
    }
    if (url.includes("/api/v3/companies/DGC/bond-signals")) {
      return makeJsonResponse(200, SAMPLE_DGC_BOND);
    }
    if (url.includes("/api/v2/companies/DGC/market-overlay")) {
      return makeJsonResponse(200, SAMPLE_DGC_OVERLAY);
    }
    if (url.includes("/api/v3/companies/DGC/suggested-peers")) {
      return makeJsonResponse(200, SAMPLE_DGC_PEERS);
    }
    if (url.includes("/api/v3/companies/DGC/anomaly-drivers")) {
      return makeJsonResponse(200, SAMPLE_DGC_ANOMALIES);
    }
    return makeJsonResponse(404, { detail: "Unexpected test URL" });
  }) as unknown as typeof fetch;

  return { fetchMock, requestedUrls, lineageCalls, handoffCalls };
}

export function makeSessionMock(
  status: SessionStatus,
  user: UserProfileResponse | null = null,
): SessionContextValue {
  return {
    status,
    user,
    lockedEmail: user?.email ?? null,
    isPrivacyShieldVisible: false,
    isLoading: status === "loading",
    isAuthenticated: status === "authenticated",
    login: jest.fn(),
    register: jest.fn(),
    signOut: jest.fn(),
    unlockWithBiometrics: jest.fn(),
    refreshProfile: jest.fn(),
    requestPasswordReset: jest.fn(),
    confirmPasswordReset: jest.fn(),
  };
}

export function createPendingExcludedFetchMock(ticker: string) {
  const requestedUrls: string[] = [];
  let resolveProfile!: (res: Response) => void;
  const pendingProfile = new Promise<Response>((resolve) => {
    resolveProfile = resolve;
  });

  const fetchMock = jest.fn((input: RequestInfo | URL) => {
    const url = String(input);
    requestedUrls.push(url);
    if (url.includes(`/api/v1/companies/${ticker}/profile`)) {
      return pendingProfile;
    }
    if (url.includes(`/api/v2/companies/${ticker}/filings`)) {
      return Promise.resolve(
        makeJsonResponse(200, {
          snapshot_id: "snap-2026-q1",
          ticker,
          issuer_id: `issuer-${ticker.toLowerCase()}`,
          items: [],
        }),
      );
    }
    return Promise.resolve(makeJsonResponse(404, { detail: "Should not request corporate routes" }));
  }) as unknown as typeof fetch;

  return { fetchMock, requestedUrls, resolveProfile: () => resolveProfile };
}
