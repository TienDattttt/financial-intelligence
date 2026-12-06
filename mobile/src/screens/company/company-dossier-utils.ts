import type {
  CompanyMarketOverlayResponse,
  CompanyProfileResponse,
  MLScoreItem,
  ShapExplanationItem,
} from "@/api/queries/company";
import { RATIO_LINEAGE_CATALOG, isCatalogRatioName } from "@/compliance/ratio-lineage-catalog";
import type { components } from "@/types/api.generated";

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
