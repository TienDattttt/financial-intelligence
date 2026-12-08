import type { components } from "@/types/api.generated";
import {
  formatDateVi,
  formatDaysVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentVi,
  formatVndBillionsVi,
  type RatioFormatType,
} from "@/utils/format-vn";
import { sanitizeTextVi } from "./legal";

export type CatalogRatioName =
  components["schemas"]["RatioLineageResponse"]["ratio_name"];
export type RatioNameV3 = CatalogRatioName;
export type RatioName = CatalogRatioName;
export type DenominatorMode =
  components["schemas"]["RatioLineageResponse"]["denominator_mode"];
export type ComplianceTone = "low" | "mid" | "high" | "neutral";

export interface RatioCatalogMeta {
  readonly ratioName: CatalogRatioName;
  readonly labelVi: string;
  readonly formatType: RatioFormatType;
  readonly denominatorMode: DenominatorMode;
}

/**
 * Exact 40-ratio catalog mirroring `RATIO_LINEAGE_CATALOG` in
 * `src/finintel/serving/queries/company.py` and `RatioLineageResponse.ratio_name`.
 * Any key outside this catalog MUST NOT call `/api/v1/companies/{ticker}/lineage`.
 */
export const RATIO_LINEAGE_CATALOG: Record<CatalogRatioName, RatioCatalogMeta> = {
  gross_margin: {
    ratioName: "gross_margin",
    labelVi: "Biên lợi nhuận gộp",
    formatType: "PERCENT",
    denominatorMode: "FLOW",
  },
  ebit_margin: {
    ratioName: "ebit_margin",
    labelVi: "Biên EBIT",
    formatType: "PERCENT",
    denominatorMode: "FLOW",
  },
  ebitda_margin: {
    ratioName: "ebitda_margin",
    labelVi: "Biên EBITDA",
    formatType: "PERCENT",
    denominatorMode: "FLOW",
  },
  operating_margin: {
    ratioName: "operating_margin",
    labelVi: "Biên lợi nhuận hoạt động",
    formatType: "PERCENT",
    denominatorMode: "FLOW",
  },
  net_profit_margin: {
    ratioName: "net_profit_margin",
    labelVi: "Biên lợi nhuận ròng",
    formatType: "PERCENT",
    denominatorMode: "FLOW",
  },
  roa: {
    ratioName: "roa",
    labelVi: "ROA (Lợi nhuận / Tổng tài sản bình quân)",
    formatType: "PERCENT",
    denominatorMode: "AVERAGE_STOCK",
  },
  roe_total: {
    ratioName: "roe_total",
    labelVi: "ROE Tổng (Vốn chủ sở hữu bình quân)",
    formatType: "PERCENT",
    denominatorMode: "AVERAGE_STOCK",
  },
  roe_parent: {
    ratioName: "roe_parent",
    labelVi: "ROE Cổ đông công ty mẹ",
    formatType: "PERCENT",
    denominatorMode: "AVERAGE_STOCK",
  },
  roic: {
    ratioName: "roic",
    labelVi: "ROIC (Lợi nhuận trên vốn đầu tư)",
    formatType: "PERCENT",
    denominatorMode: "AVERAGE_STOCK",
  },
  current_ratio: {
    ratioName: "current_ratio",
    labelVi: "Hệ số thanh toán hiện hành",
    formatType: "MULTIPLE",
    denominatorMode: "POINT_IN_TIME_STOCK",
  },
  quick_ratio: {
    ratioName: "quick_ratio",
    labelVi: "Hệ số thanh toán nhanh",
    formatType: "MULTIPLE",
    denominatorMode: "POINT_IN_TIME_STOCK",
  },
  cash_ratio: {
    ratioName: "cash_ratio",
    labelVi: "Hệ số thanh toán tiền mặt",
    formatType: "MULTIPLE",
    denominatorMode: "POINT_IN_TIME_STOCK",
  },
  ocf_to_current_liabilities: {
    ratioName: "ocf_to_current_liabilities",
    labelVi: "CFO / Nợ ngắn hạn bình quân",
    formatType: "MULTIPLE",
    denominatorMode: "AVERAGE_STOCK",
  },
  ocf_to_total_liabilities: {
    ratioName: "ocf_to_total_liabilities",
    labelVi: "CFO / Tổng nợ phải trả",
    formatType: "MULTIPLE",
    denominatorMode: "POINT_IN_TIME_STOCK",
  },
  ocf_to_total_debt: {
    ratioName: "ocf_to_total_debt",
    labelVi: "CFO / Tổng nợ vay tài chính",
    formatType: "MULTIPLE",
    denominatorMode: "POINT_IN_TIME_STOCK",
  },
  liabilities_to_assets: {
    ratioName: "liabilities_to_assets",
    labelVi: "Nợ phải trả / Tổng tài sản",
    formatType: "PERCENT",
    denominatorMode: "POINT_IN_TIME_STOCK",
  },
  financial_debt_to_assets: {
    ratioName: "financial_debt_to_assets",
    labelVi: "Nợ vay tài chính / Tổng tài sản",
    formatType: "PERCENT",
    denominatorMode: "POINT_IN_TIME_STOCK",
  },
  debt_to_equity: {
    ratioName: "debt_to_equity",
    labelVi: "Nợ vay / Vốn chủ sở hữu",
    formatType: "MULTIPLE",
    denominatorMode: "POINT_IN_TIME_STOCK",
  },
  net_debt_to_equity: {
    ratioName: "net_debt_to_equity",
    labelVi: "Nợ vay ròng / Vốn chủ sở hữu",
    formatType: "MULTIPLE",
    denominatorMode: "POINT_IN_TIME_STOCK",
  },
  net_debt_to_ebitda: {
    ratioName: "net_debt_to_ebitda",
    labelVi: "Nợ vay ròng / EBITDA",
    formatType: "MULTIPLE",
    denominatorMode: "FLOW",
  },
  interest_coverage: {
    ratioName: "interest_coverage",
    labelVi: "Hệ số khả năng trả lãi vay",
    formatType: "MULTIPLE",
    denominatorMode: "FLOW",
  },
  asset_turnover: {
    ratioName: "asset_turnover",
    labelVi: "Vòng quay tổng tài sản",
    formatType: "MULTIPLE",
    denominatorMode: "AVERAGE_STOCK",
  },
  inventory_turnover: {
    ratioName: "inventory_turnover",
    labelVi: "Vòng quay hàng tồn kho",
    formatType: "MULTIPLE",
    denominatorMode: "AVERAGE_STOCK",
  },
  receivables_turnover: {
    ratioName: "receivables_turnover",
    labelVi: "Vòng quay phải thu khách hàng",
    formatType: "MULTIPLE",
    denominatorMode: "AVERAGE_STOCK",
  },
  payables_turnover: {
    ratioName: "payables_turnover",
    labelVi: "Vòng quay phải trả người bán",
    formatType: "MULTIPLE",
    denominatorMode: "AVERAGE_STOCK",
  },
  cash_conversion_cycle: {
    ratioName: "cash_conversion_cycle",
    labelVi: "Chu kỳ chuyển đổi tiền mặt (CCC)",
    formatType: "DAYS",
    denominatorMode: "COMPOSITE",
  },
  ocf_to_net_income: {
    ratioName: "ocf_to_net_income",
    labelVi: "Chất lượng lợi nhuận (CFO / LNST)",
    formatType: "MULTIPLE",
    denominatorMode: "FLOW",
  },
  fcf_to_revenue: {
    ratioName: "fcf_to_revenue",
    labelVi: "Biên dòng tiền tự do (FCF / Doanh thu)",
    formatType: "PERCENT",
    denominatorMode: "FLOW",
  },
  accruals_to_assets: {
    ratioName: "accruals_to_assets",
    labelVi: "Tỷ lệ dồn tích trên tổng tài sản",
    formatType: "PERCENT",
    denominatorMode: "AVERAGE_STOCK",
  },
  eps_ttm_estimated: {
    ratioName: "eps_ttm_estimated",
    labelVi: "EPS ước tính (TTM / Năm)",
    formatType: "CURRENCY_PER_SHARE",
    denominatorMode: "POINT_IN_TIME_STOCK",
  },
  equity_to_assets: {
    ratioName: "equity_to_assets",
    labelVi: "Vốn chủ sở hữu / Tổng tài sản",
    formatType: "PERCENT",
    denominatorMode: "POINT_IN_TIME_STOCK",
  },
  dio: {
    ratioName: "dio",
    labelVi: "Số ngày tồn kho (DIO)",
    formatType: "DAYS",
    denominatorMode: "AVERAGE_STOCK",
  },
  dso: {
    ratioName: "dso",
    labelVi: "Số ngày phải thu (DSO)",
    formatType: "DAYS",
    denominatorMode: "AVERAGE_STOCK",
  },
  dpo: {
    ratioName: "dpo",
    labelVi: "Số ngày phải trả (DPO)",
    formatType: "DAYS",
    denominatorMode: "AVERAGE_STOCK",
  },
  revenue_growth_yoy: {
    ratioName: "revenue_growth_yoy",
    labelVi: "Tăng trưởng doanh thu YoY",
    formatType: "PERCENT",
    denominatorMode: "PRIOR_YEAR_FLOW",
  },
  ebit_growth_yoy: {
    ratioName: "ebit_growth_yoy",
    labelVi: "Tăng trưởng EBIT YoY",
    formatType: "PERCENT",
    denominatorMode: "PRIOR_YEAR_FLOW",
  },
  net_income_parent_growth_yoy: {
    ratioName: "net_income_parent_growth_yoy",
    labelVi: "Tăng trưởng LNST công ty mẹ YoY",
    formatType: "PERCENT",
    denominatorMode: "PRIOR_YEAR_FLOW",
  },
  core_operating_margin: {
    ratioName: "core_operating_margin",
    labelVi: "Biên lợi nhuận kinh doanh lõi (Core Operating Margin)",
    formatType: "PERCENT",
    denominatorMode: "FLOW",
  },
  non_core_distortion_to_assets: {
    ratioName: "non_core_distortion_to_assets",
    labelVi: "Độ lệch lợi nhuận phi cốt lõi / Tổng tài sản bình quân",
    formatType: "PERCENT",
    denominatorMode: "AVERAGE_STOCK",
  },
  core_to_ebt_ratio: {
    ratioName: "core_to_ebt_ratio",
    labelVi: "Tỷ trọng lợi nhuận lõi sau lãi vay / EBT",
    formatType: "PERCENT",
    denominatorMode: "FLOW",
  },
};

export const RATIO_LINEAGE_CATALOG_KEYS = Object.keys(
  RATIO_LINEAGE_CATALOG,
) as readonly CatalogRatioName[];

const CATALOG_KEY_SET = new Set<string>(RATIO_LINEAGE_CATALOG_KEYS);

export function isCatalogRatioName(
  name: string | null | undefined,
): name is CatalogRatioName {
  return typeof name === "string" && CATALOG_KEY_SET.has(name);
}

export function getCatalogRatioLabelVi(ratioName: string | null | undefined): string {
  if (isCatalogRatioName(ratioName)) {
    return RATIO_LINEAGE_CATALOG[ratioName].labelVi;
  }
  return "Chỉ số tài chính";
}

export const DENOMINATOR_MODE_LABELS_VI: Record<string, string> = {
  AVERAGE_STOCK: "Bình quân đầu kỳ & cuối kỳ",
  POINT_IN_TIME_STOCK: "Tại thời điểm cuối kỳ",
  FLOW: "Lưu chuyển kỳ / TTM",
  PRIOR_YEAR_FLOW: "So với cùng kỳ năm trước",
  COMPOSITE: "Chỉ số tổng hợp",
};

const INTERNAL_ENUM_RE = /^[A-Z0-9_]+$/;

function sanitizeEnumFallbackVi(raw: string, fallback: string): string {
  const trimmed = raw.trim();
  if (!trimmed || INTERNAL_ENUM_RE.test(trimmed)) {
    return fallback;
  }
  return sanitizeTextVi(trimmed, fallback);
}

export const DERIVATION_METHOD_LABELS_VI: Record<string, string> = {
  REPORTED_DIRECTLY: "Công bố trực tiếp trên BCTC",
  DERIVED_YTD_DIFF: "Tách quý từ số liệu lũy kế",
  DERIVED_ANNUAL_MINUS_9M_AUDITED_MIX: "Suy diễn Q4 (BCTC năm trừ 9 tháng)",
};

export function formatDerivationMethodLabelVi(method: string | null | undefined): string {
  if (!method) return "Chuẩn hóa theo kỳ công bố";
  const key = method.trim().toUpperCase();
  return (
    DERIVATION_METHOD_LABELS_VI[key] ??
    sanitizeEnumFallbackVi(method, "Chuẩn hóa theo kỳ công bố")
  );
}

export const PUBLISHED_AT_BASIS_LABELS_VI: Record<string, string> = {
  EXACT_FILING: "Theo ngày công bố thực tế",
  STATUTORY_LAG: "Ước tính theo hạn công bố TT96",
  LATEST_INPUT_AVAILABILITY: "Theo thành phần công bố muộn nhất",
  UNKNOWN: "Chưa rõ căn cứ ngày công bố",
};

export const TAXONOMY_LABELS_VI: Record<string, string> = {
  VAS_TT200_2014: "TT200/2014",
  VAS_TT99_2025: "TT99/2025",
  MIXED_TAXONOMY: "Giao thời TT200 → TT99",
};

export function formatTaxonomyLabelVi(version: string | null | undefined): string {
  if (!version) return "Chuẩn kế toán VAS";
  return (
    TAXONOMY_LABELS_VI[version] ?? sanitizeEnumFallbackVi(version, "Chuẩn kế toán VAS")
  );
}

export const AUDIT_STATUS_LABELS_VI: Record<string, string> = {
  AUDITED: "Đã kiểm toán",
  REVIEWED: "Đã soát xét",
  UNAUDITED: "Tự lập (chưa kiểm toán)",
};

export function formatAuditStatusLabelVi(status: string | null | undefined): string {
  if (!status) return "Chưa rõ trạng thái kiểm toán";
  const key = status.trim().toUpperCase();
  return (
    AUDIT_STATUS_LABELS_VI[key] ?? sanitizeEnumFallbackVi(status, "Theo hồ sơ công bố")
  );
}

export const AUDIT_OPINION_LABELS_VI: Record<string, string> = {
  UNQUALIFIED: "Chấp nhận toàn phần",
  UNMODIFIED: "Chấp nhận toàn phần",
  QUALIFIED: "Ý kiến ngoại trừ",
  EXCEPT_FOR: "Ý kiến ngoại trừ",
  ADVERSE: "Ý kiến trái ngược",
  DISCLAIMER: "Từ chối đưa ra ý kiến",
  NOT_APPLICABLE: "Không áp dụng kiểm toán",
};

export function formatAuditOpinionLabelVi(opinion: string | null | undefined): string | null {
  if (!opinion) return null;
  const key = opinion.trim().toUpperCase();
  const mapped = AUDIT_OPINION_LABELS_VI[key];
  if (mapped) return mapped;
  const sanitized = sanitizeEnumFallbackVi(opinion, "");
  return sanitized || null;
}

export const MODEL_ROLE_LABELS_VI: Record<string, string> = {
  SCREENING_INDICATOR: "Chỉ báo tầm soát rủi ro",
  CALIBRATED_PD_MODEL: "Mô hình xác suất kiệt quệ hiệu chỉnh",
};

export function formatModelRoleLabelVi(role: string | null | undefined): string {
  if (!role) return "Mô hình dự báo định lượng";
  const key = role.trim().toUpperCase();
  return (
    MODEL_ROLE_LABELS_VI[key] ?? sanitizeEnumFallbackVi(role, "Mô hình dự báo định lượng")
  );
}

export const ALTMAN_ZONE_LABELS_VI: Record<string, string> = {
  SAFE_ZONE: "Vùng an toàn",
  GREY_ZONE: "Vùng xám",
  DISTRESS_ZONE: "Vùng nguy cơ",
};

export const STATEMENT_TYPE_LABELS_VI: Record<string, string> = {
  INCOME_STATEMENT: "Kết quả kinh doanh",
  BALANCE_SHEET: "Bảng cân đối kế toán",
  CASH_FLOW: "Lưu chuyển tiền tệ",
};

const SOURCE_PROVIDER_LABELS_VI: Record<string, string> = {
  hose_pdf_extract: "BCTC niêm yết HOSE (PDF)",
  hnx_pdf_extract: "BCTC niêm yết HNX (PDF)",
  hnx_cbonds: "Hệ thống công bố trái phiếu HNX",
  vietcap: "Vietcap",
  iq_vietcap: "Vietcap IQ",
  cafef: "CafeF",
  vnstock: "Vnstock",
  fhsc: "BCTC niêm yết chuẩn hóa",
  manual_curated: "Kiểm định thủ công",
};

export function formatSourceProviderLabelVi(provider: string | null | undefined): string {
  if (!provider) return "BCTC doanh nghiệp niêm yết";
  const key = provider.trim().toLowerCase();
  return SOURCE_PROVIDER_LABELS_VI[key] ?? "BCTC doanh nghiệp niêm yết";
}

const RATIO_STATUS_FLAG_META_VI: Record<
  string,
  { readonly label: string; readonly tone: ComplianceTone }
> = {
  VALID: { label: "Hợp lệ", tone: "low" },
  DERIVED_Q4_INPUT: { label: "Có Q4 suy diễn", tone: "mid" },
  MIXED_TAXONOMY: { label: "Giao thời TT200 → TT99", tone: "mid" },
  MISSING_DEPRECIATION_DIRECT_CF: {
    label: "Thiếu khấu hao (LCTT trực tiếp)",
    tone: "mid",
  },
  NEGATIVE_OR_ZERO_EQUITY: { label: "VCSH âm hoặc bằng 0", tone: "high" },
  ZERO_OR_NEGATIVE_DENOMINATOR: { label: "Mẫu số không dương", tone: "high" },
  NON_POSITIVE_INVESTED_CAPITAL: { label: "Vốn đầu tư không dương", tone: "high" },
  NON_POSITIVE_EBITDA: { label: "EBITDA không dương", tone: "high" },
  NON_POSITIVE_BASE_PERIOD: { label: "Kỳ gốc không dương", tone: "high" },
  NUMERIC_OVERFLOW: { label: "Vượt ngưỡng tính toán", tone: "high" },
  NO_INTEREST_EXPENSE: { label: "Không phát sinh lãi vay", tone: "neutral" },
  MISSING_INPUT: { label: "Thiếu chỉ tiêu đầu vào", tone: "neutral" },
  MISSING_OR_INVALID_INPUT: { label: "Thiếu dữ liệu đầu vào", tone: "neutral" },
  HIGH_MANIPULATION_RISK_SCREEN: {
    label: "Cảnh báo M-Score (> -1,78)",
    tone: "high",
  },
  MISSING_PRIOR_YEAR_BASE: { label: "Thiếu dữ liệu cùng kỳ năm trước", tone: "neutral" },
  NOT_APPLICABLE_FOR_REGIME: { label: "Không áp dụng theo chuẩn ngành", tone: "neutral" },
};

export function getRatioStatusFlagMetaVi(flag: string | null | undefined): {
  readonly label: string;
  readonly tone: ComplianceTone;
} {
  if (!flag) return { label: "Hợp lệ", tone: "low" };
  return (
    RATIO_STATUS_FLAG_META_VI[flag] ?? {
      label: "Cần kiểm tra bổ sung",
      tone: "mid",
    }
  );
}

const STATEMENT_METRIC_LABELS_VI: Record<string, string> = {
  BS_BAD_DEBT_PROVISION_LT: "Dự phòng phải thu dài hạn khó đòi",
  BS_BAD_DEBT_PROVISION_ST: "Dự phòng phải thu ngắn hạn khó đòi",
  BS_CASH_AND_EQUIVALENTS: "Tiền và các khoản tương đương tiền",
  BS_CIP_LONG_TERM: "Chi phí xây dựng cơ bản dở dang",
  BS_CONVERTIBLE_BONDS: "Trái phiếu chuyển đổi",
  BS_CURRENT_ASSETS: "Tài sản ngắn hạn",
  BS_CURRENT_LIABILITIES: "Nợ ngắn hạn",
  BS_FIXED_ASSETS: "Tài sản cố định",
  BS_INTANGIBLE_FIXED_ASSETS: "Tài sản cố định vô hình",
  BS_INVENTORIES: "Hàng tồn kho",
  BS_LONG_TERM_BORROWINGS: "Vay và nợ thuê tài chính dài hạn",
  BS_LT_FINANCIAL_INVESTMENTS: "Đầu tư tài chính dài hạn",
  BS_LT_RECEIVABLES: "Các khoản phải thu dài hạn",
  BS_MINORITY_INTEREST: "Lợi ích cổ đông không kiểm soát",
  BS_NONCURRENT_ASSETS: "Tài sản dài hạn",
  BS_NONCURRENT_LIABILITIES: "Nợ dài hạn",
  BS_ORDINARY_SHARES_CAPITAL: "Vốn góp cổ phiếu phổ thông",
  BS_OTHER_NONCURRENT_ASSETS: "Tài sản dài hạn khác",
  BS_RETAINED_EARNINGS: "Lợi nhuận sau thuế chưa phân phối",
  BS_SHORT_TERM_BORROWINGS: "Vay và nợ thuê tài chính ngắn hạn",
  BS_SHORT_TERM_INVESTMENTS: "Đầu tư tài chính ngắn hạn",
  BS_SHORT_TERM_RECEIVABLES: "Các khoản phải thu ngắn hạn",
  BS_TANGIBLE_FIXED_ASSETS: "Tài sản cố định hữu hình",
  BS_TOTAL_ASSETS: "Tổng cộng tài sản",
  BS_TOTAL_EQUITY: "Vốn chủ sở hữu",
  BS_TOTAL_LIABILITIES: "Nợ phải trả",
  BS_TOTAL_LIABILITIES_AND_EQUITY: "Tổng cộng nguồn vốn",
  BS_TRADE_PAYABLES_ST: "Phải trả người bán ngắn hạn",
  BS_TRADE_RECEIVABLES_ALLOWANCE_LT: "Dự phòng phải thu khách hàng dài hạn",
  BS_TRADE_RECEIVABLES_ALLOWANCE_ST: "Dự phòng phải thu khách hàng ngắn hạn",
  BS_TRADE_RECEIVABLES_LT: "Phải thu dài hạn của khách hàng",
  BS_TRADE_RECEIVABLES_ST: "Phải thu ngắn hạn của khách hàng",
  BS_TREASURY_SHARES: "Cổ phiếu quỹ",
  CF_CAPITAL_EXPENDITURE: "Chi đầu tư TSCĐ và tài sản dài hạn",
  CF_DEPRECIATION_AMORTIZATION: "Khấu hao TSCĐ và BĐSĐT",
  CF_EQUITY_ISSUANCE_PROCEEDS: "Tiền thu từ phát hành cổ phiếu, góp vốn",
  CF_FINANCING_CASH_FLOW: "Lưu chuyển tiền thuần từ HĐ tài chính",
  CF_INVESTING_CASH_FLOW: "Lưu chuyển tiền thuần từ HĐ đầu tư",
  CF_NET_CASH_CHANGE: "Lưu chuyển tiền thuần trong kỳ",
  CF_OPERATING_CASH_FLOW: "Lưu chuyển tiền thuần từ HĐ kinh doanh",
  CF_PROCEEDS_FROM_BORROWINGS: "Tiền thu từ đi vay",
  CF_REPAYMENT_OF_BORROWINGS: "Tiền trả nợ gốc vay",
  CF_SUPPLIER_PAYMENTS: "Tiền chi trả người cung cấp",
  IS_ADMINISTRATIVE_EXPENSES: "Chi phí quản lý doanh nghiệp",
  IS_BORROWING_COSTS: "Chi phí đi vay",
  IS_CONTINUING_OPERATIONS_NET_INCOME: "LNST từ hoạt động liên tục",
  IS_COST_OF_GOODS_SOLD: "Giá vốn hàng bán",
  IS_CURRENT_INCOME_TAX: "Chi phí thuế TNDN hiện hành",
  IS_DEFERRED_INCOME_TAX: "Chi phí thuế TNDN hoãn lại",
  IS_DILUTIVE_NONCASH_EQUITY_ISSUANCE: "Phát hành cổ phiếu không thu tiền có pha loãng",
  IS_EPS_BASIC_REPORTED: "Lãi cơ bản trên cổ phiếu",
  IS_FINANCIAL_EXPENSES: "Chi phí tài chính",
  IS_FINANCIAL_REVENUE: "Doanh thu hoạt động tài chính",
  IS_GROSS_PROFIT: "Lợi nhuận gộp",
  IS_GROSS_REVENUE: "Doanh thu bán hàng và cung cấp dịch vụ",
  IS_INTEREST_EXPENSE: "Chi phí lãi vay",
  IS_INVESTMENT_PROPERTY_DISPOSAL_GAIN_LOSS: "Lãi/lỗ thanh lý BĐS đầu tư",
  IS_NET_INCOME: "Lợi nhuận sau thuế TNDN",
  IS_NET_INCOME_PARENT: "Lợi nhuận sau thuế công ty mẹ",
  IS_NET_REVENUE: "Doanh thu thuần",
  IS_OPERATING_PROFIT: "Lợi nhuận thuần từ HĐKD",
  IS_OTHER_EXPENSES: "Chi phí khác",
  IS_OTHER_INCOME: "Thu nhập khác",
  IS_OTHER_PROFIT: "Lợi nhuận khác",
  IS_PROFIT_BEFORE_TAX: "Tổng lợi nhuận kế toán trước thuế",
  IS_REVENUE_DEDUCTIONS: "Các khoản giảm trừ doanh thu",
  IS_SELLING_EXPENSES: "Chi phí bán hàng",
};

const FORMULA_TERMS_VI: Record<string, string> = {
  ...STATEMENT_METRIC_LABELS_VI,
  Avg: "Bình quân",
  TotalDebt: "Tổng nợ vay tài chính",
  CashAndSTInvestments: "Tiền & Đầu tư ngắn hạn",
  NetDebt: "Nợ vay ròng",
  ParentEquity: "VCSH công ty mẹ",
  InvestedCapital: "Vốn đầu tư",
  EstimatedShares: "Số cổ phiếu lưu hành ước tính",
  CoreOperatingProfit_TTM: "LN kinh doanh cốt lõi TTM",
  NOPAT_TTM: "LN hoạt động sau thuế (NOPAT)",
  EBITDA_TTM: "EBITDA TTM",
  EBIT_TTM: "EBIT TTM",
  EBIT: "Lợi nhuận trước lãi vay và thuế (EBIT)",
  inventory_turnover: "Vòng quay hàng tồn kho",
  receivables_turnover: "Vòng quay phải thu",
  payables_turnover: "Vòng quay phải trả",
};

export function getStatementMetricLabelVi(metricId: string): string {
  return STATEMENT_METRIC_LABELS_VI[metricId] ?? "Chỉ tiêu báo cáo tài chính";
}

export function formatFormulaVi(formula: string): string {
  const replaced = formula.replace(
    /\b([A-Za-z][A-Za-z0-9_]*)_\{t-4\}|\b([A-Za-z][A-Za-z0-9_]*)\b/g,
    (_match, lagToken: string | undefined, plainToken: string | undefined) => {
      if (lagToken) {
        const resolved = FORMULA_TERMS_VI[lagToken] ?? "Chỉ tiêu kỳ trước";
        return `${resolved} (cùng kỳ năm trước)`;
      }
      const token = plainToken ?? "";
      if (token in FORMULA_TERMS_VI) {
        return FORMULA_TERMS_VI[token];
      }
      const baseToken = token.replace(/_(t|prior)$/, "");
      if (baseToken !== token && baseToken in FORMULA_TERMS_VI) {
        const suffix = token.endsWith("_prior")
          ? " (cùng kỳ năm trước)"
          : " (kỳ hiện tại)";
        return `${FORMULA_TERMS_VI[baseToken]}${suffix}`;
      }
      if (/^(?:BS|IS|CF)_[A-Z0-9_]+$/.test(token)) {
        return "Chỉ tiêu BCTC";
      }
      return token;
    },
  );
  return sanitizeTextVi(replaced, "Công thức chuẩn hóa từ BCTC VAS");
}

export function sanitizeFilingReference(
  rawFilingId: string | null | undefined,
  periodLabel?: string,
): string {
  if (!rawFilingId) {
    return periodLabel ? `Hồ sơ BCTC (${periodLabel})` : "Hồ sơ BCTC gốc";
  }
  const cleaned = rawFilingId
    .trim()
    .replace(/\.(?:parquet|sqlite|ducklake|json|pdf)\b/gi, "")
    .replace(/\bREGIME_FALLBACK\b/gi, "")
    .replace(/\s+/g, " ")
    .trim();
  const safe = sanitizeTextVi(cleaned, "");
  if (safe && safe !== "Thông tin chỉ mang tính tham khảo phân tích định lượng.") {
    return safe.slice(0, 64);
  }
  return periodLabel ? `Hồ sơ BCTC (${periodLabel})` : "Hồ sơ BCTC gốc";
}

export function formatRedFlagCodeLabelVi(flagCode: string | null | undefined): string {
  if (!flagCode) return "Quy tắc cảnh báo";
  const match = /^RF_?0?(\d+)/i.exec(flagCode.trim().toUpperCase());
  if (match) {
    return `Quy tắc ${match[1].padStart(2, "0")}`;
  }
  return "Quy tắc cảnh báo";
}

const RED_FLAG_EVIDENCE_META_VI: Record<
  string,
  {
    readonly label: string;
    readonly format:
      | "PERCENT"
      | "VND_BILLIONS"
      | "MULTIPLE"
      | "DAYS"
      | "AUDIT_OPINION"
      | "BOOLEAN"
      | "NUMBER";
  }
> = {
  net_income_ttm: { label: "LNST TTM", format: "VND_BILLIONS" },
  cfo_ttm: { label: "CFO TTM", format: "VND_BILLIONS" },
  previous_net_income_ttm: { label: "LNST kỳ trước", format: "VND_BILLIONS" },
  previous_cfo_ttm: { label: "CFO kỳ trước", format: "VND_BILLIONS" },
  accruals_to_assets: { label: "Dồn tích / Tổng TS", format: "PERCENT" },
  revenue_growth_yoy: { label: "Tăng trưởng doanh thu YoY", format: "PERCENT" },
  trade_receivables_growth_yoy: { label: "Tăng trưởng phải thu KH YoY", format: "PERCENT" },
  dso: { label: "Số ngày thu tiền (DSO)", format: "DAYS" },
  dso_prior: { label: "DSO cùng kỳ trước", format: "DAYS" },
  dso_change_days: { label: "Biến động DSO", format: "DAYS" },
  net_non_customer_receivables_st: { label: "Phải thu ngoài KH ngắn hạn", format: "VND_BILLIONS" },
  net_non_customer_receivables_lt: { label: "Phải thu ngoài KH dài hạn", format: "VND_BILLIONS" },
  other_receivables_to_assets: { label: "Phải thu ngoài KH / Tổng TS", format: "PERCENT" },
  inventory_to_assets: { label: "Tồn kho / Tổng TS", format: "PERCENT" },
  dio: { label: "Số ngày tồn kho (DIO)", format: "DAYS" },
  dio_prior: { label: "DIO cùng kỳ trước", format: "DAYS" },
  dio_change_days: { label: "Biến động DIO", format: "DAYS" },
  gross_margin: { label: "Biên lợi nhuận gộp", format: "PERCENT" },
  gross_margin_prior: { label: "Biên gộp cùng kỳ trước", format: "PERCENT" },
  interest_coverage: { label: "EBIT / Lãi vay", format: "MULTIPLE" },
  total_debt: { label: "Tổng nợ vay", format: "VND_BILLIONS" },
  current_ratio: { label: "Thanh toán hiện hành", format: "MULTIPLE" },
  debt_to_equity: { label: "Nợ vay / VCSH", format: "MULTIPLE" },
  parent_equity: { label: "VCSH công ty mẹ", format: "VND_BILLIONS" },
  audit_opinion: { label: "Ý kiến kiểm toán", format: "AUDIT_OPINION" },
  ebt_ttm: { label: "Lợi nhuận trước thuế TTM", format: "VND_BILLIONS" },
  core_operating_profit_ttm: { label: "LN kinh doanh lõi TTM", format: "VND_BILLIONS" },
  debt_cost_ttm: { label: "Chi phí đi vay TTM", format: "VND_BILLIONS" },
  core_to_ebt_ratio: { label: "LN lõi / EBT", format: "PERCENT" },
  non_core_distortion_to_assets: { label: "Biến dạng phi lõi / TS", format: "PERCENT" },
  financial_revenue_ttm: { label: "Doanh thu tài chính TTM", format: "VND_BILLIONS" },
  other_profit_ttm: { label: "Lợi nhuận khác TTM", format: "VND_BILLIONS" },
  ip_disposal_gain_loss_ttm: { label: "Lãi/lỗ thanh lý BĐSĐT", format: "VND_BILLIONS" },
  cip_to_assets_t: { label: "XDCB dở dang / Tổng TS", format: "PERCENT" },
  cip_to_assets_prior: { label: "XDCB dở dang / TS kỳ trước", format: "PERCENT" },
  cip_growth_yoy: { label: "Tăng trưởng XDCB dở dang", format: "PERCENT" },
  tangible_fixed_assets_growth_yoy: { label: "Tăng trưởng TSCĐ hữu hình", format: "PERCENT" },
  ni_unaudited_4q_sum: { label: "Tổng LNST 4 quý tự lập", format: "VND_BILLIONS" },
  ni_audited_annual: { label: "LNST năm sau kiểm toán", format: "VND_BILLIONS" },
  audit_earnings_diff_vnd: { label: "Chênh lệch LNST hậu kiểm toán", format: "VND_BILLIONS" },
  audit_adjustment_pct: { label: "Tỷ lệ điều chỉnh hậu kiểm toán", format: "PERCENT" },
  is_filed_late: { label: "Nộp BCTC trễ hạn", format: "BOOLEAN" },
};

export interface FormattedEvidenceEntry {
  readonly label: string;
  readonly value: string;
  readonly mono?: boolean;
}

export function formatRedFlagEvidenceEntriesVi(
  evidenceJson: string | null | undefined,
): FormattedEvidenceEntry[] {
  if (!evidenceJson) return [];
  try {
    const parsed = JSON.parse(evidenceJson) as Record<string, unknown>;
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return [];
    }
    const entries: FormattedEvidenceEntry[] = [];
    for (const [key, rawVal] of Object.entries(parsed)) {
      const meta = RED_FLAG_EVIDENCE_META_VI[key];
      const label =
        meta?.label ??
        (key in STATEMENT_METRIC_LABELS_VI
          ? STATEMENT_METRIC_LABELS_VI[key]
          : null);
      if (!label) continue;

      if (meta?.format === "AUDIT_OPINION" && typeof rawVal === "string") {
        entries.push({
          label,
          value: formatAuditOpinionLabelVi(rawVal) ?? "Ngoại lệ kiểm toán",
        });
      } else if (typeof rawVal === "boolean") {
        entries.push({ label, value: rawVal ? "Có" : "Không" });
      } else if (typeof rawVal === "number" && Number.isFinite(rawVal)) {
        const format = meta?.format ?? "VND_BILLIONS";
        let formatted: string;
        switch (format) {
          case "PERCENT":
            formatted = formatPercentVi(rawVal, { decimals: 1 });
            break;
          case "VND_BILLIONS":
            formatted = formatVndBillionsVi(rawVal, {
              accountingNegative: true,
              withUnit: true,
            });
            break;
          case "MULTIPLE":
            formatted = formatMultipleVi(rawVal, 2);
            break;
          case "DAYS":
            formatted = formatDaysVi(rawVal, 0);
            break;
          case "NUMBER":
          default:
            formatted = formatNumberVi(rawVal, 2);
            break;
        }
        entries.push({ label, value: formatted, mono: true });
      } else if (typeof rawVal === "string" && rawVal.trim()) {
        const safe = sanitizeTextVi(rawVal, "");
        if (safe) {
          entries.push({
            label,
            value: /^\d{4}-\d{2}-\d{2}/.test(safe) ? formatDateVi(safe) : safe,
          });
        }
      }
    }
    return entries;
  } catch {
    return [];
  }
}

export interface PiotroskiCriterionMeta {
  readonly code: string;
  readonly groupVi: string;
  readonly labelVi: string;
}

export const PIOTROSKI_CRITERIA_META_VI: readonly PiotroskiCriterionMeta[] = [
  { code: "F1_ROA", groupVi: "Sinh lời", labelVi: "ROA dương" },
  { code: "F2_CFO", groupVi: "Sinh lời", labelVi: "Dòng tiền HĐKD (CFO) dương" },
  { code: "F3_DELTA_ROA", groupVi: "Sinh lời", labelVi: "Cải thiện ROA so với năm trước" },
  { code: "F4_ACCRUAL", groupVi: "Sinh lời", labelVi: "Chất lượng tiền mặt (CFO > LNST)" },
  { code: "F5_DELTA_LEVERAGE", groupVi: "Đòn bẩy & Thanh khoản", labelVi: "Tỷ lệ nợ dài hạn giảm hoặc ổn định" },
  { code: "F6_DELTA_LIQUIDITY", groupVi: "Đòn bẩy & Thanh khoản", labelVi: "Thanh toán hiện hành cải thiện" },
  { code: "F7_NO_DILUTION", groupVi: "Đòn bẩy & Thanh khoản", labelVi: "Không phát hành pha loãng cổ phiếu" },
  { code: "F8_DELTA_MARGIN", groupVi: "Hiệu quả hoạt động", labelVi: "Biên lợi nhuận gộp cải thiện" },
  { code: "F9_DELTA_TURNOVER", groupVi: "Hiệu quả hoạt động", labelVi: "Vòng quay tổng tài sản cải thiện" },
];

const PIOTROSKI_NA_REASON_LABELS_VI: Record<string, string> = {
  TT200_TT99_TAXONOMY_GUARD: "Không tính do giao chuẩn TT200 → TT99",
  MISSING_DILUTION_DATA: "Thiếu dữ liệu pha loãng cổ phiếu",
  MISSING_PRIOR_YEAR_BASE: "Thiếu dữ liệu kỳ gốc năm trước",
  INSUFFICIENT_COMPONENTS: "Chưa đủ 9 tiêu chí thành phần",
};

export function formatPiotroskiNaReasonVi(
  reason: string | null | undefined,
): string | null {
  if (!reason) return null;
  return (
    PIOTROSKI_NA_REASON_LABELS_VI[reason] ??
    sanitizeEnumFallbackVi(reason, "Chưa đủ dữ liệu tiêu chí thành phần")
  );
}

const BENEISH_FLAG_META_VI: Record<
  string,
  { readonly label: string; readonly tone: ComplianceTone; readonly description: string }
> = {
  VALID: {
    label: "Bình thường",
    tone: "low",
    description: "M-Score ≤ −1,78: không ghi nhận tín hiệu điều chỉnh lợi nhuận bất thường.",
  },
  HIGH_MANIPULATION_RISK_SCREEN: {
    label: "Nghi vấn điều chỉnh LN",
    tone: "high",
    description: "M-Score > −1,78: cần rà soát ghi nhận doanh thu, phải thu và dồn tích.",
  },
  MIXED_TAXONOMY: {
    label: "Chuyển chuẩn mực",
    tone: "mid",
    description: "Hai kỳ so sánh khác chuẩn mực kế toán (TT200 → TT99), chưa kết luận.",
  },
  MISSING_PRIOR_YEAR_BASE: {
    label: "Thiếu kỳ gốc năm trước",
    tone: "neutral",
    description: "Chưa đủ dữ liệu kỳ gốc cùng kỳ năm trước để tính đủ 8 biến M-Score.",
  },
  MISSING_DEPRECIATION_DIRECT_CF: {
    label: "Thiếu khấu hao",
    tone: "neutral",
    description: "LCTT lập theo phương pháp trực tiếp chưa tách khấu hao TSCĐ.",
  },
  MISSING_OR_INVALID_INPUT: {
    label: "Không đủ dữ liệu",
    tone: "neutral",
    description: "Thiếu chỉ tiêu đầu vào bắt buộc hoặc mẫu số bằng 0.",
  },
};

export function getBeneishFlagMetaVi(flag: string | null | undefined): {
  readonly label: string;
  readonly tone: ComplianceTone;
  readonly description: string;
} {
  if (!flag) {
    return {
      label: "Chưa có dữ liệu",
      tone: "neutral",
      description: "Chưa có kết quả tầm soát Beneish M-8 cho kỳ báo cáo.",
    };
  }
  return (
    BENEISH_FLAG_META_VI[flag] ?? {
      label: sanitizeEnumFallbackVi(flag, "Cần kiểm tra bổ sung"),
      tone: "mid",
      description: "Chỉ báo sàng lọc chất lượng lợi nhuận theo mô hình Beneish M-8.",
    }
  );
}

const MERTON_DTD_FLAG_LABELS_VI: Record<string, string> = {
  VALID: "Hợp lệ (EOD)",
  ZERO_FINANCIAL_DEBT: "Không có nợ vay tài chính",
  INSUFFICIENT_TRADING_SESSIONS: "Chưa đủ phiên giao dịch 1 năm",
  STALE_BCTC_DEBT: "Kỳ BCTC nợ vay đã quá hạn đối chiếu",
  MISSING_BCTC_DEBT: "Thiếu dữ liệu nợ vay BCTC",
  MISSING_DEBT_DATA: "Thiếu dữ liệu nợ vay BCTC",
  MISSING_RISK_FREE_RATE: "Thiếu lãi suất phi rủi ro",
  MISSING_SHARES: "Thiếu số cổ phiếu lưu hành PIT",
};

export function formatMertonDtdFlagLabelVi(flag: string | null | undefined): string {
  if (!flag) return "Theo dữ liệu thị trường EOD";
  const key = flag.trim().toUpperCase();
  return (
    MERTON_DTD_FLAG_LABELS_VI[key] ??
    sanitizeEnumFallbackVi(flag, "Theo dữ liệu thị trường EOD")
  );
}
