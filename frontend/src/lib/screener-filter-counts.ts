import type { ScreenerFilterState } from "@/lib/saved-screens-store";

function getV3FinancialFilterEntries(filters: ScreenerFilterState): string[] {
  return [
    filters.cluster_id,
    filters.anomaly_flag,
    filters.min_roe_parent || filters.max_roe_parent,
    filters.min_roa || filters.max_roa,
    filters.min_eps_ttm_estimated || filters.max_eps_ttm_estimated,
    filters.min_liabilities_to_assets || filters.max_liabilities_to_assets,
    filters.min_debt_to_equity || filters.max_debt_to_equity,
    filters.min_cfo_ttm || filters.max_cfo_ttm,
    filters.min_ocf_to_total_liabilities || filters.max_ocf_to_total_liabilities,
    filters.min_revenue_growth_yoy || filters.max_revenue_growth_yoy,
    filters.min_pe_ttm || filters.max_pe_ttm,
    filters.min_pb_ratio || filters.max_pb_ratio,
    filters.min_market_cap_bn_vnd || filters.max_market_cap_bn_vnd,
  ];
}

export function hasActiveV3FinancialFilters(
  filters: ScreenerFilterState,
): boolean {
  return getV3FinancialFilterEntries(filters).some(Boolean);
}

export function countAdvancedScreenerFilters(
  filters: ScreenerFilterState,
): number {
  const classicalEntries = [
    filters.beneish_flag,
    filters.min_f_score,
    filters.min_distress_prob,
    filters.max_distress_prob,
    filters.min_red_flags,
    filters.max_red_flags,
  ];
  return (
    classicalEntries.filter(Boolean).length +
    getV3FinancialFilterEntries(filters).filter(Boolean).length
  );
}
