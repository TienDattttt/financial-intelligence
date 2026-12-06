import React, { useCallback, useMemo } from "react";
import { useLocalSearchParams, useRouter } from "expo-router";

import type { ScreenerRouteFilterParams } from "@/api/queries/screener";
import { ScreenerScreen } from "@/screens/screener";

function readSingleParam(value: string | string[] | undefined): string | null {
  const raw = Array.isArray(value) ? value[0] : value;
  return typeof raw === "string" && raw.trim().length > 0 ? raw.trim() : null;
}

export default function ScreenerTabRoute(): React.ReactElement {
  const router = useRouter();
  const params = useLocalSearchParams<{
    sector?: string | string[];
    exchange?: string | string[];
    q?: string | string[];
    altman_zone?: string | string[];
    beneish_flag?: string | string[];
    min_f_score?: string | string[];
    risk_tiers?: string | string[];
  }>();

  const initialSector = readSingleParam(params.sector);
  const initialExchange = readSingleParam(params.exchange);
  const initialQ = readSingleParam(params.q);
  const initialAltmanZone = readSingleParam(params.altman_zone);
  const initialBeneishFlag = readSingleParam(params.beneish_flag);
  const initialMinFScore = readSingleParam(params.min_f_score);
  const initialRiskTiers = useMemo(() => {
    if (Array.isArray(params.risk_tiers)) {
      return params.risk_tiers;
    }
    return readSingleParam(params.risk_tiers);
  }, [params.risk_tiers]);

  const initialRouteFilters = useMemo<ScreenerRouteFilterParams>(
    () => ({
      sector: initialSector,
      exchange: initialExchange,
      q: initialQ,
      altmanZone: initialAltmanZone,
      beneishFlag: initialBeneishFlag,
      minFScore: initialMinFScore,
      riskTiers: initialRiskTiers,
    }),
    [
      initialAltmanZone,
      initialBeneishFlag,
      initialExchange,
      initialMinFScore,
      initialQ,
      initialRiskTiers,
      initialSector,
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
    maybeRouter.setParams?.({
      sector: undefined,
      exchange: undefined,
      q: undefined,
      altman_zone: undefined,
      beneish_flag: undefined,
      min_f_score: undefined,
      risk_tiers: undefined,
    });
  }, [router]);

  return (
    <ScreenerScreen
      initialSector={initialSector}
      initialRouteFilters={initialRouteFilters}
      onClearSectorParam={handleClearSectorParam}
      onClearRouteParams={handleClearRouteParams}
    />
  );
}
