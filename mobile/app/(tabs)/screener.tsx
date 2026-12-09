import React, { useCallback, useMemo } from "react";
import { useLocalSearchParams, useRouter } from "expo-router";

import {
  V3_NUMERIC_ROUTE_PARAM_KEYS,
  type ScreenerRouteFilterParams,
  type V3NumericRouteParamKey,
} from "@/api/queries/screener";
import { ScreenerScreen } from "@/screens/screener";

function readSingleParam(value: string | string[] | undefined): string | null {
  const raw = Array.isArray(value) ? value[0] : value;
  return typeof raw === "string" && raw.trim().length > 0 ? raw.trim() : null;
}

const EXTRA_ROUTE_PARAM_KEYS = [
  "min_red_flags",
  "max_red_flags",
  "min_distress_prob",
  "max_distress_prob",
  "anomaly_flag",
  "cluster_id",
  "sort_by",
  "sort_dir",
  ...V3_NUMERIC_ROUTE_PARAM_KEYS,
] as const;

type ScreenerRouteSearchParams = {
  sector?: string | string[];
  exchange?: string | string[];
  q?: string | string[];
  altman_zone?: string | string[];
  beneish_flag?: string | string[];
  min_f_score?: string | string[];
  risk_tiers?: string | string[];
  min_red_flags?: string | string[];
  max_red_flags?: string | string[];
  min_distress_prob?: string | string[];
  max_distress_prob?: string | string[];
  anomaly_flag?: string | string[];
  cluster_id?: string | string[];
  sort_by?: string | string[];
  sort_dir?: string | string[];
} & Partial<Record<V3NumericRouteParamKey, string | string[]>>;

export default function ScreenerTabRoute(): React.ReactElement {
  const router = useRouter();
  const params = useLocalSearchParams<ScreenerRouteSearchParams>();

  const initialSector = readSingleParam(params.sector);
  const initialExchange = readSingleParam(params.exchange);
  const initialQ = readSingleParam(params.q);
  const initialAltmanZone = readSingleParam(params.altman_zone);
  const initialBeneishFlag = readSingleParam(params.beneish_flag);
  const initialMinFScore = readSingleParam(params.min_f_score);
  const initialMinRedFlags = readSingleParam(params.min_red_flags);
  const initialMaxRedFlags = readSingleParam(params.max_red_flags);
  const initialMinDistressProb = readSingleParam(params.min_distress_prob);
  const initialMaxDistressProb = readSingleParam(params.max_distress_prob);
  const initialAnomalyFlag = readSingleParam(params.anomaly_flag);
  const initialClusterId = readSingleParam(params.cluster_id);
  const initialSortBy = readSingleParam(params.sort_by);
  const initialSortDir = readSingleParam(params.sort_dir);
  const initialRiskTiers = useMemo(() => {
    if (Array.isArray(params.risk_tiers)) {
      return params.risk_tiers;
    }
    return readSingleParam(params.risk_tiers);
  }, [params.risk_tiers]);

  const initialV3NumericParams = useMemo<Partial<Record<V3NumericRouteParamKey, string | null>>>(() => {
    const out: Partial<Record<V3NumericRouteParamKey, string | null>> = {};
    for (const key of V3_NUMERIC_ROUTE_PARAM_KEYS) {
      out[key] = readSingleParam(params[key]);
    }
    return out;
  }, [params]);

  const initialRouteFilters = useMemo<ScreenerRouteFilterParams>(
    () => ({
      ...initialV3NumericParams,
      sector: initialSector,
      exchange: initialExchange,
      q: initialQ,
      altmanZone: initialAltmanZone,
      beneishFlag: initialBeneishFlag,
      minFScore: initialMinFScore,
      riskTiers: initialRiskTiers,
      minRedFlags: initialMinRedFlags,
      maxRedFlags: initialMaxRedFlags,
      minDistressProb: initialMinDistressProb,
      maxDistressProb: initialMaxDistressProb,
      anomalyFlag: initialAnomalyFlag,
      clusterId: initialClusterId,
      sortBy: initialSortBy,
      sortDir: initialSortDir,
    }),
    [
      initialAltmanZone,
      initialAnomalyFlag,
      initialBeneishFlag,
      initialClusterId,
      initialExchange,
      initialMaxDistressProb,
      initialMaxRedFlags,
      initialMinDistressProb,
      initialMinFScore,
      initialMinRedFlags,
      initialQ,
      initialRiskTiers,
      initialSector,
      initialSortBy,
      initialSortDir,
      initialV3NumericParams,
    ],
  );

  const handleClearSectorParam = useCallback(() => {
    const maybeRouter = router as {
      setParams?: (next: Record<string, string | undefined>) => void;
    };
    maybeRouter.setParams?.({ sector: undefined });
  }, [router]);

  const handleClearRouteParams = useCallback(() => {
    const maybeRouter = router as {
      setParams?: (next: Record<string, string | undefined>) => void;
    };
    const cleared: Record<string, string | undefined> = {
      sector: undefined,
      exchange: undefined,
      q: undefined,
      altman_zone: undefined,
      beneish_flag: undefined,
      min_f_score: undefined,
      risk_tiers: undefined,
    };
    for (const key of EXTRA_ROUTE_PARAM_KEYS) {
      if (params[key] !== undefined) {
        cleared[key] = undefined;
      }
    }
    maybeRouter.setParams?.(cleared);
  }, [params, router]);

  return (
    <ScreenerScreen
      initialSector={initialSector}
      initialRouteFilters={initialRouteFilters}
      onClearSectorParam={handleClearSectorParam}
      onClearRouteParams={handleClearRouteParams}
    />
  );
}
