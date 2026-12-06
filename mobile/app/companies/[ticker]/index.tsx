import React, { useCallback } from "react";
import { useLocalSearchParams, useRouter } from "expo-router";

import { CompanyDossierScreen, type CompanyDossierTab } from "@/screens/company";

function readSingleParam(value: string | string[] | undefined): string | null {
  const raw = Array.isArray(value) ? value[0] : value;
  return typeof raw === "string" && raw.trim().length > 0 ? raw.trim() : null;
}

export default function CompanyDossierRoute(): React.ReactElement {
  const router = useRouter();
  const params = useLocalSearchParams<{
    ticker?: string | string[];
    tab?: string | string[];
  }>();

  const tickerParam = readSingleParam(params.ticker);
  const initialTabParam = readSingleParam(params.tab);

  const handleTabParamChange = useCallback(
    (nextTab: CompanyDossierTab) => {
      const maybeRouter = router as {
        setParams?: (next: Record<string, string | undefined>) => void;
      };
      maybeRouter.setParams?.({ tab: nextTab });
    },
    [router],
  );

  return (
    <CompanyDossierScreen
      ticker={tickerParam}
      initialTab={initialTabParam}
      onTabParamChange={handleTabParamChange}
    />
  );
}
