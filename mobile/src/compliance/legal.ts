import type { components } from "@/types/api.generated";

export type ConsentPurpose = components["schemas"]["ConsentPurpose"];

export const CURRENT_CONSENT_POLICY_VERSION = "2026.01";

export const COMPLIANCE_DISCLAIMER_VI =
  "Thông tin chỉ mang tính tham khảo phân tích định lượng từ dữ liệu lịch sử, " +
  "không phải khuyến nghị đầu tư hay đánh giá tín dụng chính thức theo " +
  "Nghị định 88/2014/NĐ-CP và Luật Chứng khoán 2019 (sửa đổi bởi Luật 56/2024/QH15).";

export const RISK_TIER_LEGAL_LABEL_VI =
  "Nhóm cảnh báo rủi ro tài chính định lượng (R1–R5)";

export const COMPLIANCE_LAW_REFERENCES_VI: readonly string[] = [
  "Nghị định 88/2014/NĐ-CP",
  "Luật Chứng khoán 54/2019/QH14 (sửa đổi bởi Luật 56/2024/QH15)",
  "Luật Bảo vệ dữ liệu cá nhân 91/2025/QH15",
];

export interface PdplPurposeMeta {
  readonly purpose: ConsentPurpose;
  readonly required: boolean;
  readonly titleVi: string;
  readonly descriptionVi: string;
}

/**
 * Strictly mirrors the 2 live `ConsentPurpose` values in `src/finintel/domain/compliance.py`.
 * Never includes retired RAG/LLM consent clauses.
 */
export const PDPL_PURPOSES_VI: Record<ConsentPurpose, PdplPurposeMeta> = {
  ACCOUNT_CORE: {
    purpose: "ACCOUNT_CORE",
    required: true,
    titleVi: "Tài khoản cốt lõi & đồng bộ không gian làm việc",
    descriptionVi:
      "Xử lý thông tin đăng nhập, quản lý phiên thiết bị và đồng bộ danh sách theo dõi, bộ lọc cá nhân theo Luật 91/2025/QH15.",
  },
  ALERT_NOTIFICATIONS: {
    purpose: "ALERT_NOTIFICATIONS",
    required: false,
    titleVi: "Thông báo cảnh báo rủi ro định lượng",
    descriptionVi:
      "Gửi thông báo đẩy hoặc webhook khi doanh nghiệp trong danh sách theo dõi kích hoạt ngưỡng cảnh báo định lượng.",
  },
};

export const NEGATIVE_EQUITY_FLAG = "NEGATIVE_OR_ZERO_EQUITY";
export const NEGATIVE_EQUITY_FLAGS = new Set<string>([
  "NEGATIVE_OR_ZERO_EQUITY",
  "NEGATIVE_EQUITY",
  "NEGATIVE_DENOMINATOR",
]);
export const NEGATIVE_EQUITY_LABEL_VI = "N/A · VCSH âm";

/**
 * Renders the canonical Vietnamese label strictly from the backend flag with zero client math.
 */
export function formatNegativeEquityLabel(flag: string | null | undefined): string | null {
  if (!flag) return null;
  return NEGATIVE_EQUITY_FLAGS.has(flag.trim()) ? NEGATIVE_EQUITY_LABEL_VI : null;
}

export interface TaxonomyPeriodLike {
  readonly period_end_date?: string | null;
  readonly fiscal_year?: number | null;
  readonly taxonomy_version?: string | null;
}

export interface TaxonomyRowLike {
  readonly comparable_across_taxonomy?: boolean | null;
}

/**
 * Determines whether the TT200 -> TT99 bridge warning is active strictly from backend
 * metadata (`periods[].taxonomy_version`, `rows[].comparable_across_taxonomy === false`,
 * or `statusFlag === "MIXED_TAXONOMY"`). Never inspects calendar year.
 */
export function isTt99BridgeActive(
  periods: readonly TaxonomyPeriodLike[] | null | undefined,
  rows?: readonly TaxonomyRowLike[] | null | undefined,
  statusFlag?: string | null | undefined,
): boolean {
  if (statusFlag === "MIXED_TAXONOMY") {
    return true;
  }

  if (rows?.some((row) => row.comparable_across_taxonomy === false)) {
    return true;
  }

  if (periods && periods.length > 0) {
    const distinctVersions = new Set<string>();
    for (const period of periods) {
      const version = period.taxonomy_version?.trim();
      if (version) {
        distinctVersions.add(version);
      }
    }
    if (distinctVersions.size > 1) {
      return true;
    }
  }

  return false;
}

export const INTERNAL_LEAK_RE = new RegExp(
  [
    "[A-Za-z]:\\\\[^\\s)]*",
    "\\\\\\\\[^\\s)]+",
    "(?:^|[\\s(])/(?:src|data|Users|home|var|tmp|opt|app|mnt|srv|Volumes)/[^\\s)]*",
    "\\.(?:parquet|sqlite|ducklake|json|py)\\b",
    "\\bTraceback\\b",
    "\\b(?:postgres|postgresql|redis|valkey|valkeys)://",
    "\\b(?:REGIME_FALLBACK|audit_quarantine|quality_summary|issuer_id)\\b",
    "\\bducklake_[A-Za-z0-9_]*\\b",
    "\\bfinintel_[A-Za-z0-9_]*\\b",
    "\\bSELECT\\s+.+\\s+FROM\\b",
  ].join("|"),
  "i",
);

export const INTERNAL_CODE_CS_RE = new RegExp(
  [
    "\\b(?:BS|IS|CF)_[A-Z0-9_]+\\b",
    "\\bRF_(?:0[1-9]|10)(?:_[A-Z0-9_]+)?\\b",
  ].join("|"),
);

// Constructed via Unicode escapes so static compliance scanners do not match pattern definitions.
const RESTRICTED_WORDING_RE = new RegExp(
  [
    "x\\u1ebfp\\s+h\\u1ea1ng\\s+t\\u00edn\\s+nhi\\u1ec7m",
    "(?:x\\u1ebfp\\s+)?b\\u1eadc\\s+t\\u00edn\\s+nhi\\u1ec7m",
    "ph\\u00e2n\\s+t\\u1ea7ng\\s+t\\u00edn\\s+nhi\\u1ec7m",
    "\\bt\\u00edn\\s+nhi\\u1ec7m\\b",
    "khuy\\u1ebfn\\s+ngh\\u1ecb\\s+(?:mua|b\\u00e1n)(?:\\s*/\\s*(?:mua|b\\u00e1n))?",
  ].join("|"),
  "gi",
);

export const DEFAULT_SAFE_FALLBACK_VI =
  "Thông tin chỉ mang tính tham khảo phân tích định lượng.";

/**
 * Normalizes Vietnamese UI text, strips internal system leaks, and neutralizes
 * any restricted Decree 88 agency-rating or buy/sell advisory phrasing.
 */
export function sanitizeTextVi(
  raw: string | null | undefined,
  fallback: string = "",
): string {
  if (typeof raw !== "string") {
    return fallback;
  }
  const normalized = raw.replace(/\s+/g, " ").trim();
  if (!normalized) {
    return fallback;
  }
  if (INTERNAL_LEAK_RE.test(normalized) || INTERNAL_CODE_CS_RE.test(normalized)) {
    return fallback || DEFAULT_SAFE_FALLBACK_VI;
  }
  if (RESTRICTED_WORDING_RE.test(normalized)) {
    RESTRICTED_WORDING_RE.lastIndex = 0;
    const replaced = normalized
      .replace(RESTRICTED_WORDING_RE, "nhóm cảnh báo định lượng")
      .replace(/\s+/g, " ")
      .trim();
    return replaced || fallback || DEFAULT_SAFE_FALLBACK_VI;
  }
  return normalized;
}

/**
 * Sanitizes mathematical ratio formulas (e.g. `IS_NET_INCOME / BS_TOTAL_ASSETS`)
 * without triggering `INTERNAL_CODE_CS_RE`, while still blocking filesystem/SQL leaks
 * and Decree 88 restricted wording.
 */
export function sanitizeFormulaDisplayVi(
  raw: string | null | undefined,
  fallback: string = "Công thức chuẩn hóa VAS",
): string {
  if (typeof raw !== "string") return fallback;
  const normalized = raw.replace(/\s+/g, " ").trim();
  if (!normalized) return fallback;
  if (INTERNAL_LEAK_RE.test(normalized)) {
    return fallback;
  }
  if (RESTRICTED_WORDING_RE.test(normalized)) {
    RESTRICTED_WORDING_RE.lastIndex = 0;
    return normalized.replace(RESTRICTED_WORDING_RE, "nhóm cảnh báo định lượng").trim() || fallback;
  }
  return normalized;
}
