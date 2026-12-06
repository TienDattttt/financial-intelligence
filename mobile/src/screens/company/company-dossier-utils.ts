import type {
  CompanyFilingItem,
  CompanyMarketOverlayResponse,
  CompanyProfileResponse,
  MLScoreItem,
  RedFlagItem,
  ShapExplanationItem,
} from "@/api/queries/company";
import { formatNegativeEquityLabel } from "@/compliance/legal";
import { RATIO_LINEAGE_CATALOG, isCatalogRatioName } from "@/compliance/ratio-lineage-catalog";
import type { components } from "@/types/api.generated";
import { formatRatioByTypeVi } from "@/utils/format-vn";

export type PriceOverlayPointItem = components["schemas"]["PriceOverlayPointItem"];

export const FINANCIAL_INSTITUTION_TICKERS = new Set<string>([
  "VCB", "BID", "CTG", "TCB", "MBB", "ACB", "VPB", "STB", "HDB", "TPB", "SHB", "LPB",
  "VIB", "MSB", "OCB", "EIB", "SSB", "BAB", "NAB", "ABB", "NVB", "PGB", "SGB", "VAB",
  "SSI", "VND", "VCI", "HCM", "SHS", "MBS", "FTS", "BSI", "AGR", "CTS", "ORS", "VIX",
  "BVS", "BVH", "BMI", "PVI", "MIG", "BIC", "PTI", "VNR",
]);

export function isExcludedCorporateEntity(
  normalizedTicker: string,
  profile?: CompanyProfileResponse,
): boolean {
  if (!normalizedTicker) return false;
  if (FINANCIAL_INSTITUTION_TICKERS.has(normalizedTicker)) return true;
  if (!profile) return false;
  const rawStatus = (profile as { readonly status?: string }).status;
  return (
    profile.accounting_regime !== "CORPORATE" ||
    profile.latest_quality_status === "EXCLUDED" ||
    rawStatus === "EXCLUDED"
  );
}

export function deduplicateRedFlags(
  flags: readonly RedFlagItem[],
): RedFlagItem[] {
  const seen = new Set<string>();
  const unique: RedFlagItem[] = [];
  for (const flag of flags) {
    const key = `${flag.flag_code}::${flag.period_end_date ?? ""}::${flag.explanation_text_vn ?? flag.flag_title_vn ?? ""}`;
    if (seen.has(key)) continue;
    seen.add(key);
    unique.push(flag);
  }
  return unique;
}

export function formatAuditStatusSummaryVi(
  auditStatusLabel: string,
  auditOpinionLabel: string | null,
  rawAuditOpinion?: string | null,
): string {
  if (!auditOpinionLabel) {
    return auditStatusLabel;
  }
  const normalizedOpinion = rawAuditOpinion?.trim().toUpperCase();
  if (
    normalizedOpinion === "NOT_APPLICABLE" ||
    auditOpinionLabel === "Không áp dụng kiểm toán"
  ) {
    return auditStatusLabel;
  }
  if (auditStatusLabel.includes("(")) {
    return `${auditStatusLabel} · ${auditOpinionLabel}`;
  }
  return `${auditStatusLabel} (${auditOpinionLabel})`;
}

export function extractNonOriginalRevisionReason(
  revisionReason: string | null | undefined,
): string {
  const raw = revisionReason?.trim() ?? "";
  if (!raw || raw.toUpperCase() === "ORIGINAL") {
    return "";
  }
  return raw;
}

export function selectLatestMlScore(
  scores: readonly MLScoreItem[] | undefined,
  periodEndDate: string | null,
): MLScoreItem | null {
  if (!scores || scores.length === 0) return null;
  const sorted = [...scores].sort((a, b) =>
    a.period_end_date.localeCompare(b.period_end_date),
  );
  if (!periodEndDate) {
    return sorted[sorted.length - 1] ?? null;
  }
  const exact = sorted.find((item) => item.period_end_date === periodEndDate);
  if (exact) return exact;
  let latestBefore: MLScoreItem | null = null;
  for (const item of sorted) {
    if (item.period_end_date <= periodEndDate) {
      latestBefore = item;
    }
  }
  return latestBefore ?? sorted[sorted.length - 1] ?? null;
}

export function selectLatestRatioRow(
  rows: readonly Record<string, unknown>[] | undefined,
  periodEndDate: string | null,
): Record<string, unknown> | null {
  if (!rows || rows.length === 0) return null;
  if (periodEndDate) {
    const exact = rows.find((row) => row.period_end_date === periodEndDate);
    if (exact) return exact;
  }
  const sorted = [...rows].sort((a, b) =>
    String(a.period_end_date ?? "").localeCompare(String(b.period_end_date ?? "")),
  );
  return sorted[sorted.length - 1] ?? null;
}

export function parseShapExplanation(
  ml: MLScoreItem | null | undefined,
): ShapExplanationItem | null {
  if (!ml) return null;
  if (ml.shap_top_drivers) {
    return ml.shap_top_drivers;
  }
  if (typeof ml.shap_top_drivers_json === "string" && ml.shap_top_drivers_json.trim()) {
    try {
      const parsed = JSON.parse(ml.shap_top_drivers_json) as Partial<ShapExplanationItem>;
      if (
        parsed &&
        typeof parsed === "object" &&
        Array.isArray(parsed.top_risk_increasing) &&
        Array.isArray(parsed.top_risk_decreasing)
      ) {
        return {
          base_value: typeof parsed.base_value === "number" ? parsed.base_value : 0,
          prediction_score:
            typeof parsed.prediction_score === "number" ? parsed.prediction_score : 0,
          other_features_delta:
            typeof parsed.other_features_delta === "number"
              ? parsed.other_features_delta
              : 0,
          top_risk_increasing: parsed.top_risk_increasing,
          top_risk_decreasing: parsed.top_risk_decreasing,
        };
      }
    } catch {
      return null;
    }
  }
  return null;
}

export function selectMertonOverlayPoint(
  overlay: CompanyMarketOverlayResponse | null | undefined,
): PriceOverlayPointItem | null {
  if (!overlay) return null;
  if (overlay.latest_valuation) {
    return overlay.latest_valuation;
  }
  if (!overlay.price_series || overlay.price_series.length === 0) {
    return null;
  }
  const sorted = [...overlay.price_series].sort((a, b) =>
    b.trade_date.localeCompare(a.trade_date),
  );
  return (
    sorted.find(
      (pt) =>
        pt.merton_dtd !== null ||
        pt.naive_edf !== null ||
        Boolean(pt.dtd_flag),
    ) ??
    sorted[0] ??
    null
  );
}

export function resolveMlFeatureFormatType(feature: string): string {
  if (isCatalogRatioName(feature)) {
    return RATIO_LINEAGE_CATALOG[feature].formatType;
  }
  const lowered = feature.toLowerCase();
  if (lowered === "piotroski_f_score") return "SCORE_9";
  if (lowered === "cross_sectional_asset_size_pct" || lowered.endsWith("_pct")) {
    return "PERCENTILE";
  }
  if (lowered === "delta_roa_4q" || lowered === "delta_liabilities_to_assets_4q") {
    return "PERCENT_POINTS";
  }
  if (
    lowered.includes("margin") ||
    lowered.includes("roa") ||
    lowered.includes("roe") ||
    lowered.includes("roic") ||
    lowered.includes("to_assets") ||
    lowered.includes("growth") ||
    lowered.includes("fcf_to_revenue") ||
    lowered.includes("distortion") ||
    lowered.includes("core_to_ebt") ||
    lowered === "equity_volatility_1y" ||
    lowered === "naive_edf"
  ) {
    return "PERCENT";
  }
  if (
    lowered.includes("dso") ||
    lowered.includes("dio") ||
    lowered.includes("dpo") ||
    lowered.includes("cycle")
  ) {
    return "DAYS";
  }
  if (
    lowered.includes("turnover") ||
    lowered.includes("coverage") ||
    lowered.includes("to_equity") ||
    lowered.includes("to_ebitda") ||
    lowered.includes("current_ratio") ||
    lowered.includes("quick_ratio") ||
    lowered.includes("cash_ratio") ||
    lowered.includes("ocf_to_")
  ) {
    return "MULTIPLE";
  }
  if (lowered === "eps_ttm_estimated") {
    return "CURRENCY_PER_SHARE";
  }
  return "NUMBER";
}

export function selectActiveRedFlags(
  redFlags: readonly RedFlagItem[] | undefined,
  activePeriodEnd: string | null | undefined,
): RedFlagItem[] {
  if (!redFlags || redFlags.length === 0) return [];
  if (!activePeriodEnd) return deduplicateRedFlags(redFlags);
  const exact = redFlags.filter((rf) => rf.period_end_date === activePeriodEnd);
  return deduplicateRedFlags(exact.length > 0 ? exact : redFlags);
}

export function selectActiveFiling(
  filings: readonly CompanyFilingItem[] | undefined,
  preferredFilingId?: string | null,
  activePeriodEnd?: string | null,
): CompanyFilingItem | null {
  if (!filings || filings.length === 0) return null;
  if (preferredFilingId) {
    const byId = filings.find((f) => f.filing_id === preferredFilingId);
    if (byId) return byId;
  }
  const sorted = [...filings].sort((a, b) => {
    const periodCmp = (b.period_end_date ?? "").localeCompare(a.period_end_date ?? "");
    if (periodCmp !== 0) return periodCmp;
    const pubCmp = (b.published_at ?? "").localeCompare(a.published_at ?? "");
    if (pubCmp !== 0) return pubCmp;
    return (b.revision_no ?? 0) - (a.revision_no ?? 0);
  });
  if (activePeriodEnd) {
    const exactPeriod = sorted.find((f) => f.period_end_date === activePeriodEnd);
    if (exactPeriod) return exactPeriod;
  }
  return sorted[0] ?? null;
}

export function resolveRatioFlag(
  ratioRow: Record<string, unknown> | null | undefined,
  metricName: string,
): string | null {
  if (!ratioRow) return null;
  const raw = ratioRow[`${metricName}_flag`];
  return typeof raw === "string" && raw.trim().length > 0 ? raw.trim() : null;
}

export function formatBenchmarkCompanyValueVi(
  metricName: string,
  companyValue: number | null | undefined,
  formatType: string | null | undefined,
  ratioRow: Record<string, unknown> | null | undefined,
): string {
  const negLabel = formatNegativeEquityLabel(resolveRatioFlag(ratioRow, metricName));
  if (negLabel) return negLabel;
  return formatRatioByTypeVi(companyValue, formatType);
}

export function formatMarketPbValueVi(
  pbRatio: number | null | undefined,
  pbFlag: string | null | undefined,
): string {
  const negLabel = formatNegativeEquityLabel(pbFlag);
  if (negLabel) return negLabel;
  return formatRatioByTypeVi(pbRatio, "MULTIPLE");
}
